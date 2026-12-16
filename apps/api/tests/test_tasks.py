from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_hats_availability import staff

T = "/api/v1/tasks"


def act(api: TestClient, tok: str, tid: str, action: str, **kw: object):  # type: ignore[no-untyped-def]
    return api.post(f"{T}/{tid}/actions", headers=h(tok), json={"action": action, **kw})


def test_task_lifecycle(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    abdul, at = staff(api, f, "Abdul")
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    yusuf, yt = staff(api, f, "Yusuf")

    # Only Bimad creates tasks.
    assert api.post(T, headers=h(at), json={"title": "Mine"}).status_code == 403
    due = (date.today() + timedelta(days=3)).isoformat()
    r = api.post(
        T,
        headers=h(f),
        json={
            "title": "Send the Lagos quote",
            "owner_id": abdul,
            "due_on": due,
            "definition_of_done": "Quote PDF sent to client",
        },
    )
    assert r.status_code == 201, r.text
    t = r.json()
    tid = t["id"]
    assert t["state"] == "assigned" and t["ack_due_at"] and t["events"][0]["kind"] == "created"
    assert datetime.fromisoformat(t["ack_due_at"]) > datetime.fromisoformat(t["assigned_at"])

    # Abdul sees it in My Tasks; Yusuf can't see it; Queen sees it on the board.
    assert [x["id"] for x in api.get(T, headers=h(at)).json()] == [tid]
    assert api.get(f"{T}/{tid}", headers=h(yt)).status_code == 404
    assert api.get(T, headers=h(yt), params={"scope": "all"}).status_code == 403
    board = api.get(f"{T}/board", headers=h(qt)).json()
    col = next(c for c in board if c["owner_name"] == "Abdul")
    assert col["awaiting_ack"] == 1
    # Queen's view is read-only.
    assert act(api, qt, tid, "verify").status_code == 403

    # Can't start before acknowledging; Bimad can't acknowledge for him.
    assert act(api, at, tid, "start").status_code == 409
    assert act(api, f, tid, "acknowledge").status_code == 403

    # Push back needs a reason; Bimad edits and re-sends.
    assert act(api, at, tid, "push_back").status_code == 422
    r = act(api, at, tid, "push_back", note="Client has not confirmed the scope")
    assert r.json()["state"] == "pushed_back"
    r = api.patch(f"{T}/{tid}", headers=h(f), json={"description": "Scope confirmed by phone"})
    assert r.json()["state"] == "assigned" and r.json()["pushback_reason"] is None

    assert act(api, at, tid, "acknowledge").json()["state"] == "acknowledged"
    assert act(api, at, tid, "start").json()["state"] == "in_progress"
    r = act(api, at, tid, "block", note="Need the price list", blocked_by_user_id=queen)
    assert r.json()["state"] == "blocked" and r.json()["blocked_by_name"] == "Queen"
    # Queen is named, so she can see and comment.
    assert act(api, qt, tid, "comment", note="Sending it now").status_code == 200

    # Due date moved later counts as a slip.
    later = (date.today() + timedelta(days=5)).isoformat()
    r = api.patch(f"{T}/{tid}", headers=h(f), json={"due_on": later}).json()
    assert r["slip_count"] == 1 and r["original_due_on"] == due

    # Done needs proof; then Bimad reopens, then verifies.
    assert act(api, at, tid, "done").status_code == 422
    r = act(api, at, tid, "done", proof="Sent 10:40, client acknowledged by email")
    assert r.json()["state"] == "done" and r.json()["blocked_reason"] is None
    assert act(api, f, tid, "reopen", note="Attach the PDF").json()["state"] == "in_progress"
    act(api, at, tid, "done", proof="PDF in shared drive /quotes/lagos.pdf")
    r = act(api, f, tid, "verify").json()
    assert r["state"] == "verified" and r["verified_at"]
    kinds = [e["kind"] for e in r["events"]]
    assert kinds[:3] == ["created", "push_back", "edited"] and kinds[-1] == "verify"
    assert api.patch(f"{T}/{tid}", headers=h(f), json={"title": "Changed"}).status_code == 409

    audit = api.get("/api/v1/audit", headers=h(f)).json()
    assert any(e["action"] == "task.verify" for e in audit["items"])

    ledger = api.get(f"{T}/ledger", headers=h(f)).json()
    row = next(x for x in ledger if x["full_name"] == "Abdul")
    assert row["assigned"] == 1 and row["pushed_back"] == 1 and row["done_on_time"] == 1
    assert row["slips"] == 1
    assert api.get(f"{T}/ledger", headers=h(at)).status_code == 403


def test_unassigned_and_cancel(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    joy, jt = staff(api, f, "Joy")
    t = api.post(T, headers=h(f), json={"title": "Plan the March event"}).json()
    assert t["state"] == "approved" and t["owner_id"] is None
    r = api.patch(f"{T}/{t['id']}", headers=h(f), json={"owner_id": joy}).json()
    assert r["state"] == "assigned" and r["owner_name"] == "Joy"
    # Can't assign to Bimad himself.
    me = api.get("/api/v1/auth/me", headers=h(f)).json()["id"]
    assert api.post(T, headers=h(f), json={"title": "Self", "owner_id": me}).status_code == 422
    assert act(api, f, t["id"], "cancel").status_code == 422
    r = act(api, f, t["id"], "cancel", note="Event moved to Q2").json()
    assert r["state"] == "cancelled"
    assert api.get(T, headers=h(jt)).json() == []
    assert len(api.get(T, headers=h(jt), params={"state": "closed"}).json()) == 1


def test_notifications(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    hussain, ht = staff(api, f, "Hussain")
    t = api.post(T, headers=h(f), json={"title": "Fix the login page", "owner_id": hussain}).json()
    inbox = api.get("/api/v1/notifications", headers=h(ht)).json()
    assert inbox["unread"] == 1 and inbox["items"][0]["record_id"] == t["id"]
    act(api, ht, t["id"], "acknowledge")
    act(api, ht, t["id"], "done", proof="Deployed")
    fin = api.get("/api/v1/notifications", headers=h(f)).json()
    assert fin["unread"] == 1 and "finished" in fin["items"][0]["title"]
    api.post("/api/v1/notifications/read", headers=h(ht), json={})
    assert api.get("/api/v1/notifications", headers=h(ht)).json()["unread"] == 0
