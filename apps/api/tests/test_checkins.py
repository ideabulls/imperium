from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from app.core import clock
from app.modules.checkins.engine import rotate
from tests.test_auth_users import founder_session, h
from tests.test_hats_availability import staff


def at(monkeypatch: pytest.MonkeyPatch, iso: str) -> None:
    t = datetime.fromisoformat(iso).replace(tzinfo=clock.WAT)
    monkeypatch.setattr(clock, "now_wat", lambda: t)


def test_rotation_covers_every_area_each_week() -> None:
    per_hat = [
        [{"h": "coord", "n": i} for i in range(2)],
        [{"h": "fin", "n": i} for i in range(3)],
        [{"h": "gov", "n": 0}],
    ]
    seen = set()
    for d in range(4, 9):  # Mon 4 to Fri 8 Jan 2027
        picked = rotate(per_hat, 2, date(2027, 1, d))
        assert len(picked) == 2
        seen |= {q["h"] for q in picked}
    assert seen == {"coord", "fin", "gov"}


def setup_team(api: TestClient) -> tuple[str, str, str, str]:
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    joy, jt = staff(api, f, "Joy")
    hats = {x["key"]: x["id"] for x in api.get("/api/v1/hats", headers=h(f)).json()}
    for key in ("coordination", "finance", "government"):
        api.put(
            f"/api/v1/hats/{hats[key]}/assignment",
            headers=h(f),
            json={"owner_id": queen, "backup_id": joy},
        )
    api.put(f"/api/v1/hats/{hats['knowledge']}/assignment", headers=h(f), json={"owner_id": joy})
    return f, queen, qt, jt


def test_checkin_flow(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, queen, qt, jt = setup_team(api)
    at(monkeypatch, "2027-01-04T08:15:00")  # Monday
    t = api.get("/api/v1/checkins/today", headers=h(qt)).json()
    assert t["status"] == "open"
    kinds = [i["kind"] for i in t["items"]]
    assert kinds.count("standing") == 0 and "week_start" in kinds  # Daily Log asks these now
    assert len([k for k in kinds if k != "standing"]) <= 8
    assert {i["hat_name"] for i in t["items"] if i["kind"] == "core"} <= {
        "Coordination",
        "Finance and accounting",
        "Government relations",
    }

    item = t["items"][0]["id"]
    r = api.put(
        f"/api/v1/checkins/today/items/{item}", headers=h(qt), json={"answer": " Two handoffs "}
    )
    assert r.json()["answer"] == {"value": "Two handoffs"}
    # Joy cannot answer Queen's question.
    assert (
        api.put(
            f"/api/v1/checkins/today/items/{item}", headers=h(jt), json={"answer": "x"}
        ).status_code
        == 404
    )

    at(monkeypatch, "2027-01-04T10:45:00")
    s = api.post("/api/v1/checkins/today/submit", headers=h(qt)).json()
    assert s["status"] == "submitted" and s["late"] is True
    assert api.post("/api/v1/checkins/today/submit", headers=h(qt)).status_code == 409

    p = api.put("/api/v1/checkins/pulse", headers=h(qt), json={"moved": "Invoice 114 paid"})
    assert p.json()["moved"] == "Invoice 114 paid"

    ov = {
        r["full_name"]: r
        for r in api.get("/api/v1/checkins/overview?day=2027-01-04", headers=h(f)).json()
    }
    assert ov["Queen"]["status"] == "submitted" and ov["Queen"]["answered"] == 1
    detail = api.get(f"/api/v1/checkins/{ov['Queen']['checkin_id']}", headers=h(f)).json()
    assert detail["pulse"]["moved"] == "Invoice 114 paid"
    # Staff cannot read the overview or each other's answers.
    assert api.get("/api/v1/checkins/overview", headers=h(jt)).status_code == 403


def test_leave_moves_questions_to_backup(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, queen, qt, jt = setup_team(api)
    api.post(
        "/api/v1/availability/leave",
        headers=h(f),
        json={
            "user_id": queen,
            "kind": "casual",
            "starts_on": "2027-01-05",
            "ends_on": "2027-01-05",
        },
    )
    at(monkeypatch, "2027-01-05T08:10:00")  # Tuesday
    q = api.get("/api/v1/checkins/today", headers=h(qt)).json()
    assert q["status"] == "none" and q["reason"] == "leave"
    j = api.get("/api/v1/checkins/today", headers=h(jt)).json()
    areas = {i["hat_name"] for i in j["items"] if i["kind"] == "core"}
    assert areas & {"Coordination", "Finance and accounting", "Government relations"}


def test_no_checkin_on_holiday_or_weekend(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, queen, qt, jt = setup_team(api)
    api.post(
        "/api/v1/availability/holidays",
        headers=h(f),
        json={"day": "2027-01-01", "name": "New Year"},
    )
    at(monkeypatch, "2027-01-01T09:00:00")
    assert api.get("/api/v1/checkins/today", headers=h(qt)).json()["reason"] == "holiday"
    at(monkeypatch, "2027-01-02T09:00:00")
    assert api.get("/api/v1/checkins/today", headers=h(qt)).json()["reason"] == "weekend"


def test_tick_builds_and_reminds(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, database: str
) -> None:
    import asyncio

    import asyncpg

    f, queen, qt, jt = setup_team(api)

    async def token() -> str:
        conn = await asyncpg.connect(database)
        try:
            return str(await conn.fetchval("select token from ops.tick_token"))
        finally:
            await conn.close()

    tok = asyncio.run(token())
    assert api.post("/internal/tick", headers={"x-tick-secret": "nope"}).status_code == 401
    at(monkeypatch, "2027-01-06T07:31:00")  # Wednesday, after the 07:30 build
    r = api.post("/internal/tick", headers={"x-tick-secret": tok}).json()
    assert r["jobs_queued"] >= 1 and r["jobs_run"] >= 1
    ov = api.get("/api/v1/checkins/overview?day=2027-01-06", headers=h(f)).json()
    assert all(o["status"] == "open" for o in ov)
    again = api.post("/internal/tick", headers={"x-tick-secret": tok}).json()
    assert again["jobs_queued"] == 0
    # The Render-side secret also works.
    assert (
        api.post("/internal/tick", headers={"x-tick-secret": "test-tick-secret"}).status_code == 200
    )
    at(monkeypatch, "2027-01-06T10:31:00")
    api.post("/internal/tick", headers={"x-tick-secret": tok})

    # The deadline job leaves a reminder notification for each open check-in.
    async def reminders() -> int:
        conn = await asyncpg.connect(database)
        try:
            return int(
                await conn.fetchval(
                    "select count(*) from core.notifications where kind = 'checkin.reminder'"
                )
            )
        finally:
            await conn.close()

    assert asyncio.run(reminders()) == 2
