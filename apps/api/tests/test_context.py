"""Company Context: open sharing at any time, Bimad-only posts, files, and
what Imperium reads in the 10:30 analysis."""

import asyncio
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.storage import get_storage
from app.modules.brief import engine
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff


def test_context_sharing(api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, "2027-01-09T21:40:00+01:00")  # Saturday night: no time limits
    f = founder_session(api)["access_token"]
    _, jt = staff(api, f, "Joy", is_knowledge_curator=True)
    _, at_ = staff(api, f, "Abdul")
    _, qt = staff(api, f, "Queen")

    # A company-wide post; no title needed, the first line becomes the title.
    r = api.post(
        "/api/v1/hub",
        headers=h(at_),
        json={
            "kind": "happening",
            "body": "Client X moved their office to Lekki.\nNew address soon.",
        },
    )
    assert r.status_code == 201, r.text
    pub = r.json()
    assert pub["title"] == "Client X moved their office to Lekki."
    assert pub["visibility"] == "everyone"

    # A post shared with Bimad only.
    r = api.post(
        "/api/v1/hub",
        headers=h(at_),
        json={
            "kind": "concern",
            "title": "Vendor asking for cash",
            "body": "The printing vendor asked for cash without a receipt.",
            "visibility": "bimad",
        },
    )
    assert r.status_code == 201, r.text
    priv = r.json()

    # Who sees what.
    assert {p["id"] for p in api.get("/api/v1/hub", headers=h(f)).json()} == {
        pub["id"],
        priv["id"],
    }
    assert {p["id"] for p in api.get("/api/v1/hub", headers=h(at_)).json()} == {
        pub["id"],
        priv["id"],
    }
    assert [p["id"] for p in api.get("/api/v1/hub", headers=h(qt)).json()] == [pub["id"]]
    assert api.get(f"/api/v1/hub/{priv['id']}", headers=h(qt)).status_code == 404
    assert api.get(f"/api/v1/hub/{priv['id']}", headers=h(jt)).status_code == 404
    assert (
        api.post(f"/api/v1/hub/{priv['id']}/comments", headers=h(qt), json={"body": "?"})
    ).status_code == 404
    only = api.get("/api/v1/hub?visibility=bimad", headers=h(f)).json()
    assert [p["id"] for p in only] == [priv["id"]]

    # Bimad hears about both; the curator only about the company-wide one.
    fn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(f)).json()["items"]]
    assert any("with you only: Vendor asking for cash" in t for t in fn)
    assert any("with everyone: Client X moved" in t for t in fn)
    jn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(jt)).json()["items"]]
    assert any("Client X moved" in t for t in jn)
    assert not any("Vendor" in t for t in jn)

    # Bimad replies privately; the author is told.
    r = api.post(
        f"/api/v1/hub/{priv['id']}/comments", headers=h(f), json={"body": "Thanks, I'll call them."}
    )
    assert r.status_code == 201
    an = [n["kind"] for n in api.get("/api/v1/notifications", headers=h(at_)).json()["items"]]
    assert "hub.comment" in an

    # Files: author only; the same people who see the post can open them.
    r = api.post(
        f"/api/v1/hub/{priv['id']}/files",
        headers=h(qt),
        json={"file_name": "x.jpg", "size_bytes": 10},
    )
    assert r.status_code == 404
    r = api.post(
        f"/api/v1/hub/{priv['id']}/files",
        headers=h(at_),
        json={"file_name": "vendor chat.jpg", "note": "Screenshot", "size_bytes": 300},
    )
    assert r.status_code == 201, r.text
    up = r.json()
    fid = up["file"]["id"]
    big = api.post(
        f"/api/v1/hub/{pub['id']}/files",
        headers=h(at_),
        json={"file_name": "huge.mp4", "size_bytes": 30 * 1024 * 1024},
    )
    assert big.status_code == 413
    assert api.post(f"/api/v1/hub/files/{fid}/confirm", headers=h(at_)).status_code == 409
    path = up["upload_url"].split("memory://attachments/")[1].split("?")[0]
    assert path.startswith("context/")
    store: Any = get_storage()
    store.objects[f"attachments/{path}"] = 300
    assert api.post(f"/api/v1/hub/files/{fid}/confirm", headers=h(at_)).json()["status"] == "stored"
    assert api.get(f"/api/v1/hub/files/{fid}/download", headers=h(f)).status_code == 200
    assert api.get(f"/api/v1/hub/files/{fid}/download", headers=h(qt)).status_code == 404
    assert (
        api.get(f"/api/v1/hub/{priv['id']}", headers=h(f)).json()["files"][0]["note"]
        == "Screenshot"
    )

    # Imperium reads the weekend's posts on Monday morning.
    async def facts() -> list[dict[str, Any]]:
        app_pool = db._pool
        await db.open_pool(database)
        try:
            async with db.transaction() as conn:
                await conn.execute(
                    "update knowledge.hub_posts set created_at = '2027-01-09T21:40:00+01'"
                )
                return await engine.shared_context(conn, date(2027, 1, 11))
        finally:
            await db.close_pool()
            db._pool = app_pool

    ctx = asyncio.run(facts())
    assert {c["title"] for c in ctx} == {
        "Client X moved their office to Lekki.",
        "Vendor asking for cash",
    }
    by = {c["title"]: c for c in ctx}
    assert by["Vendor asking for cash"]["only_bimad"] is True
    assert by["Vendor asking for cash"]["files"] == [
        {"file": "vendor chat.jpg", "note": "Screenshot"}
    ]
    secs = {
        s["key"]: s
        for s in engine.rules_sections(
            {"people": [], "followups_answered": [], "shared_context": ctx}
        )
    }
    assert secs["risks"]["items"][0]["text"] == "Concern (to you only): Vendor asking for cash"
    assert secs["context"]["items"][0]["text"].startswith("Happening: Client X")
