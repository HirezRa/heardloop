"""Voice profile zip export/import rules (#82). Pure functions, no database."""

import io
import stat
import zipfile
from datetime import UTC, datetime

import pytest

from heardloop import voice_profile_zip as vzip
from heardloop.voice_profile import VoiceProfileView

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def _view(**kw: object) -> VoiceProfileView:
    base: dict[str, object] = {
        "voice": "Short sentences.\nNo jargon.",
        "audience": "Founders of small teams.",
        "story_bank": ["We cut churn by 12% in 2025.", "First customer came from a meetup.\nIt took a year."],
        "topics": ["pricing", "hiring"],
        "never_say": ["synergy"],
        "private_notes": "do not export me",
        "share_what_worked": True,
        "is_empty": False,
        "updated_at": None,
    }
    base.update(kw)
    return VoiceProfileView(**base)  # type: ignore[arg-type]


def _zip(entries: dict[str, bytes], *, method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=method) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_export_has_exactly_the_five_files_and_no_private_notes() -> None:
    raw = vzip.build_zip(_view(), NOW)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        assert sorted(zf.namelist()) == sorted(vzip.FILE_NAMES)
        joined = b"".join(zf.read(n) for n in zf.namelist())
    assert b"do not export me" not in joined
    assert len(raw) <= vzip.MAX_ZIP_BYTES


def test_round_trip_keeps_every_field() -> None:
    view = _view()
    fields = vzip.parse_files(vzip.read_zip(vzip.build_zip(view, NOW)))
    assert fields.voice == view.voice
    assert fields.audience == view.audience
    assert fields.story_bank == view.story_bank
    assert fields.topics == view.topics
    assert fields.never_say == view.never_say


def test_round_trip_of_an_empty_profile() -> None:
    view = _view(voice="", audience="", story_bank=[], topics=[], never_say=[])
    fields = vzip.parse_files(vzip.read_zip(vzip.build_zip(view, NOW)))
    assert (fields.voice, fields.audience, fields.story_bank, fields.topics, fields.never_say) == (
        "",
        "",
        [],
        [],
        [],
    )


def test_crlf_and_bom_are_accepted() -> None:
    files = vzip.read_zip(_zip({"voice.md": "\ufeff# Voice\r\n\r\nWarm.\r\n".encode()}))
    assert vzip.parse_files(files).voice == "Warm."


@pytest.mark.parametrize(
    "name",
    ["notes.md", "dir/voice.md", "../voice.md", "/voice.md", "C:voice.md", "VOICE.md", "voice.md/"],
)
def test_other_names_paths_and_directories_are_rejected(name: str) -> None:
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(_zip({"voice.md": b"# Voice\n", name: b"x"}))
    assert err.value.code == "profile_zip_bad_name"


def test_duplicate_entries_are_rejected() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("voice.md", b"a")
        with pytest.warns(UserWarning):
            zf.writestr("voice.md", b"b")
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(buf.getvalue())
    assert err.value.code == "profile_zip_bad_name"


def test_too_many_entries_are_rejected() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf, pytest.warns(UserWarning):
        for _ in range(vzip.MAX_ENTRIES + 1):
            zf.writestr("voice.md", b"a")
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(buf.getvalue())
    assert err.value.code == "profile_zip_too_many_entries"


def test_symlink_entry_is_rejected() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("voice.md")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, b"/etc/passwd")
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(buf.getvalue())
    assert err.value.code == "profile_zip_not_a_file"


def test_encrypted_entry_is_rejected() -> None:
    raw = bytearray(_zip({"voice.md": b"# Voice\n"}, method=zipfile.ZIP_STORED))
    # Set the "encrypted" general-purpose flag in both the local header and the central directory.
    for sig in (b"PK\x03\x04", b"PK\x01\x02"):
        at = raw.find(sig)
        flag_at = at + (6 if sig == b"PK\x03\x04" else 8)
        raw[flag_at] |= 0x1
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(bytes(raw))
    assert err.value.code == "profile_zip_encrypted"


def test_zip_bomb_ratio_is_rejected() -> None:
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(_zip({"voice.md": b"a" * 150_000}))
    assert err.value.code == "profile_zip_ratio"


def test_oversized_entry_is_rejected() -> None:
    data = bytes(range(256)) * ((vzip.MAX_ENTRY_BYTES // 256) + 2)
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(_zip({"voice.md": data}, method=zipfile.ZIP_STORED))
    assert err.value.code == "profile_zip_entry_too_large"


def test_oversized_zip_and_garbage_are_rejected() -> None:
    with pytest.raises(vzip.ZipRejectedError) as big:
        vzip.read_zip(b"x" * (vzip.MAX_ZIP_BYTES + 1))
    assert big.value.code == "profile_zip_too_large"
    with pytest.raises(vzip.ZipRejectedError) as junk:
        vzip.read_zip(b"not a zip")
    assert junk.value.code == "profile_zip_invalid"


def test_non_utf8_is_rejected() -> None:
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(_zip({"voice.md": b"\xff\xfe\x00bad"}))
    assert err.value.code == "profile_zip_not_utf8"


def test_zip_with_only_agents_md_is_empty() -> None:
    with pytest.raises(vzip.ZipRejectedError) as err:
        vzip.read_zip(_zip({"AGENTS.md": b"# hi\n"}))
    assert err.value.code == "profile_zip_empty"


def test_merge_and_replace_rules() -> None:
    view = _view()
    incoming = vzip.ProfileFields(voice="Warm.", story_bank=["New story."], topics=["Pricing", "sales"])
    merged = vzip.apply_import(view, incoming, {"voice": "merge", "story_bank": "replace", "rules": "merge"})
    assert merged.voice == "Short sentences.\nNo jargon.\n\nWarm."
    assert merged.story_bank == ["New story."]
    assert merged.topics == ["pricing", "hiring", "sales"]  # case-insensitive union
    assert merged.never_say == ["synergy"]  # rules.md had no never-say section
    assert merged.audience == view.audience  # not in the zip
    assert merged.private_notes == "do not export me"


def test_skip_and_merge_of_text_already_present_change_nothing() -> None:
    view = _view()
    incoming = vzip.ProfileFields(voice="No jargon.", audience="Someone else")
    merged = vzip.apply_import(view, incoming, {"voice": "merge", "audience": "skip"})
    assert merged == view


def test_preview_marks_the_changed_line() -> None:
    view = _view()
    files = vzip.read_zip(vzip.build_zip(view, NOW))
    files["voice.md"] = files["voice.md"].replace("No jargon.", "Plain words.")
    rows = {r["key"]: r for r in vzip.preview(view, files)}
    assert rows["voice"]["changed"] is True
    ops = {(d["op"], d["text"]) for d in rows["voice"]["diff"]}  # type: ignore[union-attr]
    assert ("remove", "No jargon.") in ops and ("add", "Plain words.") in ops
    assert rows["audience"]["changed"] is False and rows["audience"]["present"] is True
