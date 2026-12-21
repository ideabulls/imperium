"""Employee profiles (S10): Bimad edits, staff read their own, areas carry
primary/secondary, and staff corrections go through Company Context for
Bimad's approval."""

import pytest
from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_hats_availability import staff


def _full(abdul: str) -> dict[str, object]:
    return {
        "job_title": "Client and vendor coordinator",
        "job_description": "Coordinates clients, vendors, logistics and invoice follow-up.",
        "other_duties": "Auditor liaison",
        "skills": [{"name": "Negotiation", "level": "expert"}, {"name": "Excel"}],
        "experience": "Five years in logistics.",
        "years_in_role": 3.5,
        "decision_authority": "Approves vendor quotes up to the limit.",
        "spend_limit": 500000,
        "spend_currency": "NGN",
        "working_days": [5, 1, 2, 3, 4, 4],
        "start_time": "08:30",
        "end_time": "17:30",
        "reports_to": None,
        "may_direct": [abdul],
        "outside_projects": ["Immigration renewals", "  "],
        "capacity_points": 24,
        "kpi_targets": {"done_on_time": 85},
    }


def test_profiles(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    abdul, at_ = staff(api, f, "Abdul")

    # Every new account starts with a default profile.
    p = api.get(f"/api/v1/users/{queen}/profile", headers=h(f)).json()
    assert p["full_name"] == "Queen" and p["capacity_points"] == 20
    assert p["working_days"] == [1, 2, 3, 4, 5] and p["start_time"] == "08:00:00"
    assert p["areas"] == [] and p["skills"] == []

    # Bimad saves a full profile.
    r = api.put(f"/api/v1/users/{queen}/profile", headers=h(f), json=_full(abdul))
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["working_days"] == [1, 2, 3, 4, 5]
    assert p["skills"][1] == {"name": "Excel", "level": "working"}
    assert p["outside_projects"] == ["Immigration renewals"]
    assert p["capacity_points"] == 24 and p["spend_currency"] == "NGN"
    assert p["may_direct"] == [abdul]

    # Areas show with their weight.
    hats = api.get("/api/v1/hats", headers=h(f)).json()
    assert hats[0]["weight"] is None
    r = api.put(
        f"/api/v1/hats/{hats[0]['id']}/assignment",
        headers=h(f),
        json={"owner_id": queen, "backup_id": abdul},
    ).json()
    assert r["weight"] == "primary"
    r = api.put(
        f"/api/v1/hats/{hats[1]['id']}/assignment",
        headers=h(f),
        json={"owner_id": queen, "weight": "secondary"},
    ).json()
    assert r["weight"] == "secondary"
    areas = api.get(f"/api/v1/users/{queen}/profile", headers=h(qt)).json()["areas"]
    assert [(a["role"], a["weight"]) for a in areas] == [
        ("owner", "primary"),
        ("owner", "secondary"),
    ]
    aa = api.get(f"/api/v1/users/{abdul}/profile", headers=h(at_)).json()["areas"]
    assert [(a["role"], a["name"]) for a in aa] == [("backup", hats[0]["name"])]

    # Staff read their own profile only, and cannot edit it.
    assert api.get(f"/api/v1/users/{queen}/profile", headers=h(at_)).status_code == 404
    assert (
        api.put(f"/api/v1/users/{queen}/profile", headers=h(qt), json=_full(abdul)).status_code
        == 403
    )

    # Bad values are refused.
    bad = [
        {"capacity_points": 0},
        {"capacity_points": 201},
        {"working_days": []},
        {"working_days": [0, 1]},
        {"start_time": "18:00", "end_time": "08:00"},
        {"spend_limit": 100, "spend_currency": None},
        {"spend_currency": "ngn"},
        {"years_in_role": -1},
        {"reports_to": queen},
        {"may_direct": [queen]},
        {"reports_to": "00000000-0000-0000-0000-000000000999"},
        {"job_title": "x"},
        {"skills": [{"name": "Excel", "level": "guru"}]},
    ]
    for change in bad:
        r = api.put(f"/api/v1/users/{queen}/profile", headers=h(f), json={**_full(abdul), **change})
        assert r.status_code == 422, (change, r.text)
    assert api.get(f"/api/v1/users/{queen}/profile", headers=h(f)).json()["capacity_points"] == 24

    # The change is audited.
    audit = api.get("/api/v1/audit?verify=true&limit=200", headers=h(f)).json()
    ev = [e for e in audit["items"] if e["action"] == "profile.updated"]
    assert len(ev) == 1 and ev[0]["after"]["capacity_points"] == 24
    assert ev[0]["before"]["capacity_points"] == 20
    assert audit["chain_ok"] is True


def test_profile_corrections(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    _, jt = staff(api, f, "Joy", is_knowledge_curator=True)

    # Queen sends a correction; it is always Bimad-only and pending.
    r = api.post(
        "/api/v1/hub",
        headers=h(qt),
        json={
            "kind": "profile_update",
            "title": "Missing responsibility",
            "body": "I also handle customs clearance for client shipments.",
            "visibility": "everyone",
        },
    )
    assert r.status_code == 201, r.text
    post = r.json()
    assert post["visibility"] == "bimad" and post["review_status"] == "pending"

    # Joy (curator) cannot see it; Bimad can, and is notified.
    assert api.get(f"/api/v1/hub/{post['id']}", headers=h(jt)).status_code == 404
    pending = api.get("/api/v1/hub?kind=profile_update", headers=h(f)).json()
    assert [p["id"] for p in pending] == [post["id"]]
    fn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(f)).json()["items"]]
    assert any("profile correction for your approval" in t for t in fn)

    # Only Bimad reviews, only profile corrections, only once.
    assert (
        api.post(
            f"/api/v1/hub/{post['id']}/review", headers=h(qt), json={"decision": "approved"}
        ).status_code
        == 403
    )
    other = api.post(
        "/api/v1/hub", headers=h(qt), json={"body": "Client visit went well today."}
    ).json()
    assert other["review_status"] is None
    assert (
        api.post(
            f"/api/v1/hub/{other['id']}/review", headers=h(f), json={"decision": "approved"}
        ).status_code
        == 409
    )
    r = api.post(
        f"/api/v1/hub/{post['id']}/review",
        headers=h(f),
        json={"decision": "approved", "note": "Added to your profile."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["review_status"] == "approved"
    assert r.json()["review_note"] == "Added to your profile."
    assert (
        api.post(
            f"/api/v1/hub/{post['id']}/review", headers=h(f), json={"decision": "declined"}
        ).status_code
        == 409
    )
    qn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(qt)).json()["items"]]
    assert any("Bimad approved your profile correction" in t for t in qn)

    # Bimad edits profiles directly rather than sending corrections.
    assert (
        api.post(
            "/api/v1/hub",
            headers=h(f),
            json={"kind": "profile_update", "body": "Change my own profile please."},
        ).status_code
        == 422
    )


def test_primary_areas_asked_more_often() -> None:
    from datetime import date, timedelta

    from app.modules.checkins.engine import rotate

    per_hat = [
        [{"h": "primary", "n": i} for i in range(3)],
        [{"h": "secondary", "n": i} for i in range(3)],
    ]
    counts = {"primary": 0, "secondary": 0}
    d = date(2027, 1, 4)
    for _ in range(20):  # four working weeks
        if d.weekday() < 5:
            picked = rotate(per_hat, 2, d, [True, False])
            assert len(picked) == 2 and len({id(q) for q in picked}) == 2
            for q in picked:
                counts[q["h"]] += 1
        d += timedelta(days=1)
    assert counts["primary"] >= 1.5 * counts["secondary"] > 0, counts
    # All areas of one weight: the rotation is unchanged.
    d = date(2027, 1, 4)
    assert rotate(per_hat, 2, d, [True, True]) == rotate(per_hat, 2, d)


def test_schedule_capacity_and_area_gaps(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_checkins import at
    from tests.test_escalations import run_eval

    at(monkeypatch, "2027-01-08T08:15:00")  # Friday
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    abdul, at_ = staff(api, f, "Abdul")
    hats = {x["key"]: x["id"] for x in api.get("/api/v1/hats", headers=h(f)).json()}
    for key in ("coordination", "sales"):
        api.put(f"/api/v1/hats/{hats[key]}/assignment", headers=h(f), json={"owner_id": abdul})

    # Abdul works Monday to Thursday: no check-in on Friday.
    full = _full(queen)
    api.put(
        f"/api/v1/users/{abdul}/profile",
        headers=h(f),
        json={**full, "may_direct": [], "working_days": [1, 2, 3, 4], "capacity_points": 4},
    )
    assert api.get("/api/v1/checkins/today", headers=h(at_)).json()["status"] == "none"
    at(monkeypatch, "2027-01-07T08:15:00")  # Thursday
    assert api.get("/api/v1/checkins/today", headers=h(at_)).json()["status"] == "open"

    # Board shows load against weekly capacity.
    for title in ("Quote A", "Quote B"):
        api.post(
            "/api/v1/tasks",
            headers=h(f),
            json={"title": title, "owner_id": abdul, "effort_size": "medium"},
        )
    board = {c["owner_name"]: c for c in api.get("/api/v1/tasks/board", headers=h(f)).json()}
    assert board["Abdul"]["load"] == 6 and board["Abdul"]["capacity"] == 4
    assert board["Queen"]["capacity"] == 20

    # Never-assigned areas raise nothing; an area whose owner leaves alerts Bimad.
    assert run_eval(database, "2027-01-07")["opened"] == 0
    api.post(f"/api/v1/users/{abdul}/deactivate", headers=h(f))
    run_eval(database, "2027-01-07")
    esc = [
        e
        for e in api.get("/api/v1/escalations", headers=h(f)).json()
        if e["rule_key"] == "area_unowned"
    ]
    assert len(esc) == 2 and {e["level"] for e in esc} == {2}
    fn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(f)).json()["items"]]
    assert any("Area without an active owner" in t for t in fn)
    # Reassigning clears it at the next run.
    api.put(
        f"/api/v1/hats/{hats['coordination']}/assignment", headers=h(f), json={"owner_id": queen}
    )
    assert run_eval(database, "2027-01-07")["resolved"] == 1
