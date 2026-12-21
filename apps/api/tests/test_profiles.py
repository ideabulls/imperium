"""Employee profiles (S10): Bimad edits, staff read their own, areas carry
primary/secondary, and staff corrections go through Company Context for
Bimad's approval."""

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
