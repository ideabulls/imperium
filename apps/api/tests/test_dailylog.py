"""Daily Log: writing, late logs, privacy, missed logs and escalation,
attachments, the monthly archive, and task proposals that link back."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.storage import get_storage
from app.jobs.handlers import HANDLERS
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff

LOG = {
    "did": "Sent quote to Client X",
    "blocked": "Client X has not paid invoice 114",
    "need": "Call from Bimad to Client X",
    "learned": "Immigration now wants originals",
}


def job(database: str, kind: str, day: str) -> str:
    async def go() -> str:
        app_pool = db._pool
        await db.open_pool(database)
        try:
            return await HANDLERS[kind]({"day": day})
        finally:
            await db.close_pool()
            db._pool = app_pool

    return asyncio.run(go())


def sql(database: str, fn: Callable[[asyncpg.Connection], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        conn = await asyncpg.connect(database)
        try:
            return await fn(conn)
        finally:
            await conn.close()

    return asyncio.run(go())


def team(api: TestClient) -> tuple[str, str, str, str, str, str]:
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    return f, abdul, at_, queen, qt, ""


def test_write_edit_and_privacy(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, abdul, at_, _, qt, _ = team(api)
    at(monkeypatch, "2027-01-04T14:00:00")  # Monday, before 15:00
    t = api.get("/api/v1/daily-log/today", headers=h(at_)).json()
    assert t["today"]["needed"] and not t["today"]["editable"]
    r = api.put("/api/v1/daily-log/2027-01-04", headers=h(at_), json=LOG)
    assert r.status_code == 409 and "15:00" in r.json()["error"]["message"]

    at(monkeypatch, "2027-01-04T17:10:00")
    r = api.put("/api/v1/daily-log/2027-01-04", headers=h(at_), json=LOG)
    assert r.status_code == 200, r.text
    log = r.json()
    assert log["status"] == "on_time" and log["blocker_status"] == "open"
    # Edit after 18:00 keeps "on time".
    at(monkeypatch, "2027-01-04T21:00:00")
    r = api.put("/api/v1/daily-log/2027-01-04", headers=h(at_), json={**LOG, "blocked": "Nothing"})
    assert r.json()["status"] == "on_time" and r.json()["blocker_status"] == "none"

    # Only the author and Bimad can read it; the coordinator cannot.
    assert api.get(f"/api/v1/daily-log/{log['id']}", headers=h(qt)).status_code == 404
    assert api.get(f"/api/v1/daily-log/{log['id']}", headers=h(f)).status_code == 200
    assert api.get("/api/v1/daily-log/overview", headers=h(qt)).status_code == 403
    ov = api.get("/api/v1/daily-log/overview?day=2027-01-04", headers=h(f)).json()
    assert {r["full_name"]: r["status"] for r in ov} == {"Abdul": "on_time", "Queen": "pending"}

    # Next day the log is locked.
    at(monkeypatch, "2027-01-05T16:00:00")
    r = api.put("/api/v1/daily-log/2027-01-04", headers=h(at_), json=LOG)
    assert r.status_code == 409

    # Bimad replies; Abdul is told.
    r = api.put(f"/api/v1/daily-log/{log['id']}/reply", headers=h(f), json={"text": "Good catch"})
    assert r.json()["founder_reply"] == "Good catch"
    notes = api.get("/api/v1/notifications", headers=h(at_)).json()["items"]
    assert any("Good catch" in n["title"] for n in notes)

    # Bimad passes the learning to the curator as a knowledge draft.
    r = api.post(f"/api/v1/daily-log/{log['id']}/send-to-curator", headers=h(f))
    assert r.status_code == 200 and r.json()["outcomes"][0]["kind"] == "knowledge"


def test_missed_late_and_escalation(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, abdul, at_, queen, qt, _ = team(api)
    at(monkeypatch, "2027-01-04T17:00:00")
    assert job(database, "dailylog.remind", "2027-01-04") == "2 reminders"
    for d in ("2027-01-04", "2027-01-05", "2027-01-06"):
        job(database, "day.close", d)

    # Queen writes Wednesday's log late on Thursday morning.
    at(monkeypatch, "2027-01-07T09:00:00")
    t = api.get("/api/v1/daily-log/today", headers=h(qt)).json()
    assert t["previous"]["day"] == "2027-01-06" and t["previous"]["editable"]
    r = api.put("/api/v1/daily-log/2027-01-06", headers=h(qt), json=LOG)
    assert r.json()["status"] == "late"
    # Monday is too far back.
    assert api.put("/api/v1/daily-log/2027-01-04", headers=h(qt), json=LOG).status_code == 409

    at(monkeypatch, "2027-01-07T17:00:00")
    assert api.put("/api/v1/daily-log/2027-01-07", headers=h(qt), json=LOG).status_code == 200
    # Abdul missed 4 logs this week: escalated to Bimad (L2). Queen has 2.
    res = job(database, "day.close", "2027-01-07")
    assert "daily logs missed" in res

    rows = sql(
        database,
        lambda c: c.fetch(
            "select rule_key, level, title from work.escalations where rule_key = "
            "'daily_log_missed' and status = 'open'"
        ),
    )
    assert len(rows) == 1 and rows[0]["level"] == 2 and "Abdul" in rows[0]["title"]
    k = api.get(f"/api/v1/kpis/{abdul}", headers=h(f))
    assert k.status_code in (200, 404)


def test_attachments_and_archive(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, abdul, at_, queen, qt, _ = team(api)
    at(monkeypatch, "2027-01-04T16:00:00")
    big = api.post(
        "/api/v1/daily-log/2027-01-04/files",
        headers=h(at_),
        json={"file_name": "video.mp4", "note": "Site visit", "size_bytes": 30 * 1024 * 1024},
    )
    assert big.status_code == 413
    r = api.post(
        "/api/v1/daily-log/2027-01-04/files",
        headers=h(at_),
        json={
            "file_name": "meeting notes.txt",
            "note": "Transcript of call with Client X",
            "content_type": "text/plain",
            "size_bytes": 120,
        },
    )
    assert r.status_code == 201, r.text
    up = r.json()
    fid = up["file"]["id"]
    assert up["upload_url"].startswith("memory://attachments/daily-logs/2027-01/")
    # Not uploaded yet.
    assert api.post(f"/api/v1/daily-log/files/{fid}/confirm", headers=h(at_)).status_code == 409
    path = up["upload_url"].split("memory://attachments/")[1].split("?")[0]
    store: Any = get_storage()
    store.objects[f"attachments/{path}"] = 120
    store.texts[f"attachments/{path}"] = "Client X agreed to pay on Friday."
    c = api.post(f"/api/v1/daily-log/files/{fid}/confirm", headers=h(at_))
    assert c.json()["status"] == "stored"
    api.put("/api/v1/daily-log/2027-01-04", headers=h(at_), json=LOG)
    t = api.get("/api/v1/daily-log/today", headers=h(at_)).json()
    assert t["today"]["log"]["files"][0]["note"] == "Transcript of call with Client X"

    # The coordinator can download it (archive duty) but not read the log.
    assert api.get(f"/api/v1/daily-log/files/{fid}/download", headers=h(qt)).status_code == 200

    # February 1st-10th: reminders go to Bimad first, Queen from the 5th.
    at(monkeypatch, "2027-02-02T09:00:00")
    assert job(database, "dailylog.archive_remind", "2027-02-02") == "1 archive reminders"
    assert job(database, "dailylog.archive_remind", "2027-02-05") == "2 archive reminders"
    assert job(database, "dailylog.archive_remind", "2027-02-11") == "0 archive reminders"

    m = api.get("/api/v1/daily-log/archive/month", headers=h(qt)).json()
    assert m["month"] == "2027-01" and not m["archived"] and len(m["files"]) == 1
    links = api.post("/api/v1/daily-log/archive/links", headers=h(qt), json={"month": "2027-01"})
    assert links.json()[0]["zip_path"] == "Abdul/2027-01-04/meeting_notes.txt"
    assert api.get("/api/v1/daily-log/archive/month", headers=h(at_)).status_code == 403
    bad = api.post(
        "/api/v1/daily-log/archive",
        headers=h(qt),
        json={"month": "2027-01", "drive_link": "https://example.com/x"},
    )
    assert bad.status_code == 422
    link = "https://drive.google.com/drive/folders/abc"
    r = api.post(
        "/api/v1/daily-log/archive", headers=h(qt), json={"month": "2027-01", "drive_link": link}
    )
    assert r.status_code == 200 and r.json()["archived"]
    assert f"attachments/{path}" not in store.objects
    d = api.get(f"/api/v1/daily-log/files/{fid}/download", headers=h(at_)).json()
    assert d == {"url": link, "archived": True}
    notes = api.get("/api/v1/notifications", headers=h(f)).json()["items"]
    assert any("archived 1 Daily Log files" in n["title"] for n in notes)


def test_task_proposal_links_back(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, abdul, at_, _, _, _ = team(api)
    at(monkeypatch, "2027-01-04T16:00:00")
    log = api.put("/api/v1/daily-log/2027-01-04", headers=h(at_), json=LOG).json()

    async def draft(conn: asyncpg.Connection) -> None:
        await conn.execute(
            """insert into ai.drafts (capability_key, subject_user_id, risk, title, body)
               values ('task.from_log', $1, 'medium', 'Suggested task', $2::jsonb)""",
            abdul,
            json.dumps(
                {"user_id": abdul, "title": "Chase invoice 114 with Client X", "log_id": log["id"]}
            ),
        )

    sql(database, draft)
    q = api.get("/api/v1/queue", headers=h(f)).json()
    r = api.post(f"/api/v1/queue/{q[0]['id']}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 200, r.text
    mine = api.get("/api/v1/daily-log/mine", headers=h(at_)).json()[0]
    assert mine["blocker_status"] == "picked_up"
    assert mine["outcomes"][0]["kind"] == "task" and "invoice 114" in mine["outcomes"][0]["text"]
    tasks = api.get("/api/v1/tasks", headers=h(at_)).json()
    assert any(t["title"] == "Chase invoice 114 with Client X" for t in tasks)
    r = api.post(f"/api/v1/daily-log/{log['id']}/clear", headers=h(at_))
    assert r.json()["blocker_status"] == "cleared"
