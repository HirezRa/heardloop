"""Voice profile as a folder of Markdown files in a .zip (#82). Standard-library ``zipfile`` only.

Private notes are never exported and never read back. Text values are never logged.
"""

from __future__ import annotations

import difflib
import io
import stat
import zipfile
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from heardloop.voice_profile import VoiceProfileView

MAX_ZIP_BYTES = 1024 * 1024
MAX_ENTRY_BYTES = 200 * 1024
MAX_ENTRIES = 10
MAX_RATIO = 100

VOICE = "voice.md"
AUDIENCE = "audience.md"
STORY_BANK = "story-bank.md"
RULES = "rules.md"
AGENTS = "AGENTS.md"
FILE_NAMES = (VOICE, AUDIENCE, STORY_BANK, RULES, AGENTS)
# The files an import can change, in the order the preview lists them. AGENTS.md is for other agents only.
IMPORT_KEYS: dict[str, str] = {"voice": VOICE, "audience": AUDIENCE, "story_bank": STORY_BANK, "rules": RULES}

_TOPICS_HEADING = "## topics"
_NEVER_SAY_HEADING = "## never say"

Mode = Literal["skip", "merge", "replace"]


class ZipRejectedError(ValueError):
    """The upload is not an acceptable profile zip. ``code`` is the API error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ProfileFields:
    """The importable fields. ``None`` means the zip did not carry that field."""

    voice: str | None = None
    audience: str | None = None
    story_bank: list[str] | None = None
    topics: list[str] | None = None
    never_say: list[str] | None = None


# --- export -------------------------------------------------------------------------------------


def _text_file(title: str, body: str) -> str:
    body = body.strip()
    return f"# {title}\n\n{body}\n" if body else f"# {title}\n"


def _bullets(items: list[str]) -> str:
    lines: list[str] = []
    for item in items:
        first, *rest = item.strip().splitlines() or [""]
        lines.append(f"- {first}")
        lines.extend(f"  {line}" if line.strip() else "" for line in rest)
    return "\n".join(lines)


def render_voice(view: VoiceProfileView) -> str:
    return _text_file("Voice", view.voice)


def render_audience(view: VoiceProfileView) -> str:
    return _text_file("Audience", view.audience)


def render_story_bank(view: VoiceProfileView) -> str:
    items = [s for s in view.story_bank if s.strip()]
    return _text_file("Story bank", _bullets(items))


def render_rules(view: VoiceProfileView) -> str:
    topics = _bullets([t for t in view.topics if t.strip()])
    never = _bullets([w for w in view.never_say if w.strip()])
    parts = ["# Rules", "", "## Topics", ""]
    if topics:
        parts += [topics, ""]
    parts += ["## Never say", ""]
    if never:
        parts += [never, ""]
    return "\n".join(parts).rstrip("\n") + "\n"


AGENTS_TEXT = """# AGENTS.md

A writer profile exported from Heardloop. Use it as context when drafting LinkedIn posts for this writer.

- `voice.md`: how the writer sounds.
- `audience.md`: who the posts are for.
- `story-bank.md`: true stories and numbers. Do not invent facts that are not here.
- `rules.md`: topics the writer covers, and words never to use.

Publishing stays in Heardloop. Private notes are not part of this export.
"""


def render_files(view: VoiceProfileView) -> dict[str, str]:
    return {
        VOICE: render_voice(view),
        AUDIENCE: render_audience(view),
        STORY_BANK: render_story_bank(view),
        RULES: render_rules(view),
        AGENTS: AGENTS_TEXT,
    }


def build_zip(view: VoiceProfileView, now: datetime) -> bytes:
    buf = io.BytesIO()
    stamp = (now.year, now.month, now.day, now.hour, now.minute, now.second)
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, text in render_files(view).items():
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            zf.writestr(info, text.encode("utf-8"))
    return buf.getvalue()


# --- import -------------------------------------------------------------------------------------


def read_zip(raw: bytes) -> dict[str, str]:
    """The allowed Markdown files in ``raw``, decoded. Raises ZipRejectedError on anything unexpected."""
    if len(raw) > MAX_ZIP_BYTES:
        raise ZipRejectedError("profile_zip_too_large")
    if not raw:
        raise ZipRejectedError("profile_zip_empty")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, EOFError):
        raise ZipRejectedError("profile_zip_invalid") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ZipRejectedError("profile_zip_too_many_entries")
        seen: set[str] = set()
        for info in infos:
            _check_entry(info, seen)
        files: dict[str, str] = {}
        for info in infos:
            files[info.filename] = _read_entry(zf, info)
    if not any(name in files for name in IMPORT_KEYS.values()):
        raise ZipRejectedError("profile_zip_empty")
    return files


def _check_entry(info: zipfile.ZipInfo, seen: set[str]) -> None:
    name = info.filename
    if info.is_dir() or "/" in name or "\\" in name or name.startswith("/") or ".." in name or ":" in name:
        raise ZipRejectedError("profile_zip_bad_name")
    if name not in FILE_NAMES or name in seen:
        raise ZipRejectedError("profile_zip_bad_name")
    seen.add(name)
    if info.flag_bits & 0x1:
        raise ZipRejectedError("profile_zip_encrypted")
    # Unix file type from the upper bits; zips made on Windows carry none.
    file_type = stat.S_IFMT(info.external_attr >> 16)
    if file_type and file_type != stat.S_IFREG:
        raise ZipRejectedError("profile_zip_not_a_file")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ZipRejectedError("profile_zip_invalid")
    if info.file_size > MAX_ENTRY_BYTES:
        raise ZipRejectedError("profile_zip_entry_too_large")
    if info.file_size > 0 and info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise ZipRejectedError("profile_zip_ratio")


def _read_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
    try:
        with zf.open(info) as fh:
            data = fh.read(MAX_ENTRY_BYTES + 1)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
        raise ZipRejectedError("profile_zip_invalid") from None
    # The header sizes can lie: check what was actually inflated.
    if len(data) > MAX_ENTRY_BYTES:
        raise ZipRejectedError("profile_zip_entry_too_large")
    if len(data) > MAX_RATIO * max(info.compress_size, 1):
        raise ZipRejectedError("profile_zip_ratio")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ZipRejectedError("profile_zip_not_utf8") from None
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _drop_title(text: str) -> list[str]:
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and lines[0].startswith("# "):
        lines.pop(0)
    return lines


def parse_text(text: str) -> str:
    return "\n".join(_drop_title(text)).strip()


def parse_bullets(lines: list[str]) -> list[str]:
    items: list[list[str]] = []
    for line in lines:
        if line.startswith("- ") or line == "-":
            items.append([line[2:]])
        elif items:
            items[-1].append(line[2:] if line.startswith("  ") else line)
        elif line.strip():
            items.append([line])
    return [s for s in ("\n".join(parts).strip() for parts in items) if s]


def parse_rules(text: str) -> tuple[list[str] | None, list[str] | None]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in _drop_title(text):
        heading = line.strip().casefold()
        if heading.startswith("## "):
            current = heading if heading in (_TOPICS_HEADING, _NEVER_SAY_HEADING) else None
            if current is not None:
                sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    topics = sections.get(_TOPICS_HEADING)
    never = sections.get(_NEVER_SAY_HEADING)
    return (
        parse_bullets(topics) if topics is not None else None,
        parse_bullets(never) if never is not None else None,
    )


def parse_files(files: dict[str, str]) -> ProfileFields:
    topics: list[str] | None = None
    never: list[str] | None = None
    if RULES in files:
        topics, never = parse_rules(files[RULES])
    return ProfileFields(
        voice=parse_text(files[VOICE]) if VOICE in files else None,
        audience=parse_text(files[AUDIENCE]) if AUDIENCE in files else None,
        story_bank=parse_bullets(_drop_title(files[STORY_BANK])) if STORY_BANK in files else None,
        topics=topics,
        never_say=never,
    )


# --- merge --------------------------------------------------------------------------------------


def merge_text(current: str, incoming: str | None, mode: Mode) -> str:
    if incoming is None or mode == "skip":
        return current
    if mode == "replace":
        return incoming
    cur, inc = current.strip(), incoming.strip()
    if not inc or inc in cur:
        return current
    if not cur:
        return inc
    return f"{cur}\n\n{inc}"


def merge_list(current: list[str], incoming: list[str] | None, mode: Mode, *, fold: bool) -> list[str]:
    if incoming is None or mode == "skip":
        return list(current)
    base = [] if mode == "replace" else list(current)
    keys = {(s.casefold() if fold else s.strip()) for s in base}
    for item in incoming:
        key = item.casefold() if fold else item.strip()
        if key in keys:
            continue
        keys.add(key)
        base.append(item)
    return base


def apply_import(view: VoiceProfileView, incoming: ProfileFields, modes: dict[str, Mode]) -> VoiceProfileView:
    """The profile after the import. Private notes and the "what worked" switch are kept as they are."""
    rules = modes.get("rules", "skip")
    return VoiceProfileView(
        voice=merge_text(view.voice, incoming.voice, modes.get("voice", "skip")),
        audience=merge_text(view.audience, incoming.audience, modes.get("audience", "skip")),
        story_bank=merge_list(
            view.story_bank, incoming.story_bank, modes.get("story_bank", "skip"), fold=False
        ),
        topics=merge_list(view.topics, incoming.topics, rules, fold=True),
        never_say=merge_list(view.never_say, incoming.never_say, rules, fold=True),
        private_notes=view.private_notes,
        share_what_worked=view.share_what_worked,
        is_empty=view.is_empty,
        updated_at=view.updated_at,
    )


def _incoming_view(view: VoiceProfileView, incoming: ProfileFields) -> VoiceProfileView:
    return apply_import(view, incoming, dict.fromkeys(IMPORT_KEYS, "replace"))


def preview(view: VoiceProfileView, files: dict[str, str]) -> list[dict[str, object]]:
    """Per importable file: whether the zip has it, whether it differs, and a line diff (current -> zip)."""
    incoming = _incoming_view(view, parse_files(files))
    current_files = render_files(view)
    incoming_files = render_files(incoming)
    out: list[dict[str, object]] = []
    for key, name in IMPORT_KEYS.items():
        if name not in files:
            out.append({"key": key, "name": name, "present": False, "changed": False, "diff": []})
            continue
        before = current_files[name].splitlines()
        after = incoming_files[name].splitlines()
        diff = [
            {"op": "add" if line[0] == "+" else "remove" if line[0] == "-" else "same", "text": line[2:]}
            for line in difflib.ndiff(before, after)
            if line[:1] in ("+", "-", " ")
        ]
        out.append({"key": key, "name": name, "present": True, "changed": before != after, "diff": diff})
    return out
