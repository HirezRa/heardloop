"""Format starter pack (#79) catalog and import endpoint."""

import os

import pytest
from fastapi.testclient import TestClient

from heardloop.template_starters import STARTER_TEMPLATES, starter_pack
from tests.test_auth_integration import World, client, login, world  # noqa: F401
from tests.test_posts_integration import _h
from tests.test_templates_integration import _tpl

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


def test_starter_pack_catalog_shape() -> None:
    pack = starter_pack()
    assert pack is not STARTER_TEMPLATES
    assert len(pack) == 24
    assert len(pack) == len(STARTER_TEMPLATES)
    names = [t["name"] for t in pack]
    assert len(names) == len(set(names))
    assert sum(1 for t in pack if "en" in t["tags"]) == 12
    assert sum(1 for t in pack if "he" in t["tags"]) == 12
    for item in pack:
        assert "starter" in item["tags"]
        assert item["name"].strip()
        assert "{{" in item["body"] or item["body"].strip()
        # Mutating a returned copy must not change the catalog.
        item["name"] = "mutated"
    assert STARTER_TEMPLATES[0]["name"] != "mutated"


@pytestmark_db
def test_import_starters_adds_then_skips(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "viewer@example.com")
    assert client.post(f"{_tpl(world)}/import-starters", headers=_h(client)).status_code == 403

    client.cookies.clear()
    login(client, "editor@example.com")
    first = client.post(f"{_tpl(world)}/import-starters", headers=_h(client))
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["total"] == 24
    assert data["added"] == 24
    assert data["skipped"] == 0

    listed = client.get(_tpl(world), headers=_h(client)).json()
    starter_names = {t["name"] for t in listed if "starter" in t["tags"]}
    assert len(starter_names) == 24

    # Second import never overwrites; all skipped.
    second = client.post(f"{_tpl(world)}/import-starters", headers=_h(client))
    assert second.status_code == 200, second.text
    assert second.json() == {"added": 0, "skipped": 24, "total": 24}

    # Pre-existing name still skipped; body unchanged.
    one = next(t for t in listed if t["name"] == "Checklist (EN)")
    client.patch(
        f"{_tpl(world)}/{one['id']}",
        json={"body": "custom body keep me"},
        headers=_h(client),
    )
    third = client.post(f"{_tpl(world)}/import-starters", headers=_h(client))
    assert third.json()["skipped"] == 24
    kept = client.get(f"{_tpl(world)}/{one['id']}", headers=_h(client)).json()
    assert kept["body"] == "custom body keep me"
