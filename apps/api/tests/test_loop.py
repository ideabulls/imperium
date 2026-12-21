"""Sprint 4: the daily loop without AI."""

import asyncio
import json

import asyncpg
import pytest
from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff

INS = "/api/v1/instructions"


def test_instructions_release_and_read(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    joy, jt = staff(api, f, "Joy")
    at(monkeypatch, "2027-01-04T10:45:00")  # Monday after the check-in deadline
    task = api.post(
        "/api/v1/tasks", headers=h(f), json={"title": "Visit Ikeja client", "owner_id": abdul}
    ).json()

    b = api.get(f"{INS}/board", headers=h(f)).json()
    assert b["day"] == "2027-01-04" and not b["released"]
    row = next(r for r in b["rows"] if r["full_name"] == "Abdul")
    assert row["sheet"] is None and row["open_tasks"][0]["number"] == task["number"]

    # Nothing to release yet.
    assert api.post(f"{INS}/release", headers=h(f)).status_code == 409
    # Task item must be the person's own task.
    bad = api.post(
        f"{INS}/items",
        headers=h(f),
        json={"user_id": joy, "kind": "task", "text": "x", "task_id": task["id"]},
    )
    assert bad.status_code == 422
    s = api.post(
        f"{INS}/items",
        headers=h(f),
        json={"user_id": abdul, "kind": "focus", "text": "Close the Ikeja deal"},
    ).json()
    s = api.post(
        f"{INS}/items",
        headers=h(f),
        json={
            "user_id": abdul,
            "kind": "task",
            "text": "Visit before 14:00",
            "task_id": task["id"],
        },
    ).json()
    assert len(s["items"]) == 2 and s["items"][1]["task_number"] == task["number"]
    extra = api.post(
        f"{INS}/items", headers=h(f), json={"user_id": joy, "text": "Draft the event budget"}
    ).json()
    api.delete(f"{INS}/items/{extra['items'][0]['id']}", headers=h(f))

    # Staff see nothing before release; staff can't release.
    assert api.get(f"{INS}/today", headers=h(at_)).json()["sheet"] is None
    assert api.post(f"{INS}/release", headers=h(at_)).status_code == 403
    r = api.post(f"{INS}/release", headers=h(f)).json()
    assert r == {"released": 1, "skipped_empty": 1}

    mine = api.get(f"{INS}/today", headers=h(at_)).json()["sheet"]
    assert mine["status"] == "released" and mine["read_at"] is None
    assert api.delete(f"{INS}/items/{mine['items'][0]['id']}", headers=h(f)).status_code == 409
    assert api.post(f"{INS}/today/read", headers=h(at_)).json()["sheet"]["read_at"]
    # A correction after release resets the read receipt and notifies.
    s = api.post(
        f"{INS}/items",
        headers=h(f),
        json={"user_id": abdul, "text": "Correction: visit after 15:00"},
    ).json()
    assert s["items"][-1]["added_after_release"] and s["read_at"] is None
    inbox = api.get("/api/v1/notifications", headers=h(at_)).json()
    assert inbox["items"][0]["kind"] == "instructions.added"


def test_followup_goes_first(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    yusuf, yt = staff(api, f, "Yusuf")
    at(monkeypatch, "2027-01-04T07:00:00")  # before the check-in is built
    fu = api.post(
        "/api/v1/followups",
        headers=h(f),
        json={"user_id": yusuf, "question": "Did the client sign the scope?"},
    ).json()
    assert fu["ask_on"] == "2027-01-04" and fu["status"] == "pending"
    t = api.get("/api/v1/checkins/today", headers=h(yt)).json()
    assert t["items"][0]["kind"] == "follow_up"
    # Added while today's check-in is open: goes on top straight away.
    fu2 = api.post(
        "/api/v1/followups",
        headers=h(f),
        json={"user_id": yusuf, "question": "When is the next site visit?"},
    ).json()
    assert fu2["status"] == "asked"
    t = api.get("/api/v1/checkins/today", headers=h(yt)).json()
    assert t["items"][0]["prompt"] == "When is the next site visit?"
    api.put(
        f"/api/v1/checkins/today/items/{t['items'][1]['id']}",
        headers=h(yt),
        json={"answer": "Yes, signed on Friday"},
    )
    done = api.get("/api/v1/followups", headers=h(f), params={"status": "answered"}).json()
    assert done[0]["answer"] == "Yes, signed on Friday"
    assert "answered" in api.get("/api/v1/notifications", headers=h(f)).json()["items"][0]["title"]
    # Cancel removes the unanswered question from the open check-in.
    api.post(f"/api/v1/followups/{fu2['id']}/cancel", headers=h(f))
    t = api.get("/api/v1/checkins/today", headers=h(yt)).json()
    assert all(i["prompt"] != "When is the next site visit?" for i in t["items"])

    # After submitting, a new follow-up waits for the next working day.
    api.post("/api/v1/checkins/today/submit", headers=h(yt))
    fu3 = api.post(
        "/api/v1/followups", headers=h(f), json={"user_id": yusuf, "question": "Invoice sent?"}
    ).json()
    assert fu3["ask_on"] == "2027-01-05"


def test_queue(api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    hussain, ht = staff(api, f, "Hussain")
    at(monkeypatch, "2027-01-05T11:00:00")

    async def seed() -> list[str]:
        conn = await asyncpg.connect(database)
        ids = []
        for risk, cap, body in [
            (
                "low",
                "instruction.item",
                {
                    "user_id": hussain,
                    "day": "2027-01-05",
                    "kind": "guidance",
                    "text": "Back up the DB",
                },
            ),
            ("low", "followup.question", {"user_id": hussain, "question": "Is staging stable?"}),
            ("high", "instruction.item", {"user_id": hussain, "text": "Rewrite the API"}),
        ]:
            ids.append(
                str(
                    await conn.fetchval(
                        """insert into ai.drafts
                             (capability_key, subject_user_id, risk, title, body)
                   values ($1, $2, $3::ai.risk_level, 'Draft', $4::jsonb) returning id""",
                        cap,
                        hussain,
                        risk,
                        json.dumps(body),
                    )
                )
            )
        await conn.close()
        return ids

    low1, low2, high = asyncio.run(seed())
    q = api.get("/api/v1/queue", headers=h(f)).json()
    assert len(q) == 3 and q[0]["subject_name"] == "Hussain"
    assert api.get("/api/v1/queue", headers=h(ht)).status_code == 403
    assert (
        api.post(
            "/api/v1/queue/batch-approve", headers=h(f), json={"ids": [low1, high]}
        ).status_code
        == 409
    )
    assert api.post(
        "/api/v1/queue/batch-approve", headers=h(f), json={"ids": [low1, low2]}
    ).json() == {"approved": 2}
    board = api.get(f"{INS}/board", headers=h(f)).json()
    sheet = board["rows"][0]["sheet"]
    assert sheet["items"][0]["source"] == "ai" and sheet["items"][0]["text"] == "Back up the DB"
    assert api.get("/api/v1/followups", headers=h(f)).json()[0]["question"] == "Is staging stable?"
    # High risk: reject needs a reason; edit-and-approve records the edit.
    assert (
        api.post(
            f"/api/v1/queue/{high}/decide", headers=h(f), json={"decision": "reject"}
        ).status_code
        == 422
    )
    d = api.post(
        f"/api/v1/queue/{high}/decide",
        headers=h(f),
        json={
            "decision": "approve",
            "edited_body": {"user_id": hussain, "text": "List what the API rewrite would take"},
            "mistake_type": "wrong_priority",
        },
    ).json()
    assert d["status"] == "edited_approved"
    assert (
        api.post(
            f"/api/v1/queue/{high}/decide", headers=h(f), json={"decision": "approve"}
        ).status_code
        == 409
    )
    assert api.get("/api/v1/queue", headers=h(f)).json() == []


def test_commitments(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    joy, jt = staff(api, f, "Joy")
    at(monkeypatch, "2027-01-04T09:00:00")
    w = api.put(
        "/api/v1/commitments",
        headers=h(jt),
        json={"outcomes": ["Event venue booked", "Handbook chapter 2", "Leave policy"]},
    ).json()
    assert w["week_start"] == "2027-01-04" and len(w["items"]) == 3 and w["can_edit"]
    w = api.put(
        "/api/v1/commitments",
        headers=h(jt),
        json={"outcomes": ["Event venue booked", "Handbook chapter 2"]},
    ).json()
    assert len(w["items"]) == 2
    assert (
        api.put("/api/v1/commitments", headers=h(f), json={"outcomes": ["x y z"]}).status_code
        == 403
    )
    at(monkeypatch, "2027-01-08T16:00:00")  # Friday
    w = api.get("/api/v1/commitments", headers=h(jt)).json()
    assert w["closing"]
    cid = w["items"][1]["id"]
    assert (
        api.post(
            f"/api/v1/commitments/{cid}/close", headers=h(jt), json={"status": "partly"}
        ).status_code
        == 422
    )
    w = api.post(
        f"/api/v1/commitments/{cid}/close",
        headers=h(jt),
        json={"status": "partly", "note": "Waiting on Bimad's review"},
    ).json()
    assert w["items"][1]["status"] == "partly" and not w["can_edit"]
    assert (
        api.post(
            f"/api/v1/commitments/{cid}/close", headers=h(qt), json={"status": "done"}
        ).status_code
        == 404
    )
    team = api.get("/api/v1/commitments/team", headers=h(qt)).json()
    assert next(r for r in team if r["full_name"] == "Joy")["items"][1]["status"] == "partly"
    assert api.get("/api/v1/commitments/team", headers=h(jt)).status_code == 403


def test_reminders(api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.jobs.handlers import afternoon_escalations, midday_reminders

    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    at(monkeypatch, "2027-01-04T11:00:00")
    api.post(
        f"{INS}/items", headers=h(f), json={"user_id": abdul, "day": "2027-01-04", "text": "Go"}
    )
    api.post(f"{INS}/release", headers=h(f), params={"day": "2027-01-04"})

    async def run() -> tuple[str, str, str]:
        from app.core import db

        await db.open_pool(database)
        try:
            a = await midday_reminders({"day": "2027-01-04"})
            b = await midday_reminders({"day": "2027-01-04"})
            c = await afternoon_escalations({"day": "2027-01-04"})
        finally:
            await db.close_pool()
        return a, b, c

    a, b, c = asyncio.run(run())
    assert a == "1 reminders" and b == "0 reminders" and c == "1 escalations"
