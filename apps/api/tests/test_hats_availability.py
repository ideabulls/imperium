from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h


def staff(api: TestClient, token: str, name: str, **flags: bool) -> tuple[str, str]:
    """Create a staff member, set their password; returns (user id, access token)."""
    email = f"{name.lower()}@example.com"
    r = api.post(
        "/api/v1/users", headers=h(token), json={"full_name": name, "email": email, **flags}
    ).json()
    s = api.post(
        "/api/v1/auth/sign-in", json={"email": email, "password": r["temporary_password"]}
    ).json()
    api.post(
        "/api/v1/auth/password",
        headers=h(s["access_token"]),
        json={"current_password": r["temporary_password"], "new_password": "Changed2027x"},
    )
    s2 = api.post("/api/v1/auth/sign-in", json={"email": email, "password": "Changed2027x"}).json()
    return r["user"]["id"], s2["access_token"]


def test_hats_assignment(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    joy, _ = staff(api, f, "Joy")
    hats = api.get("/api/v1/hats", headers=h(qt)).json()
    assert len(hats) == 12 and hats[0]["key"] == "coordination"
    coord = hats[0]["id"]
    bad = api.put(
        f"/api/v1/hats/{coord}/assignment",
        headers=h(f),
        json={"owner_id": queen, "backup_id": queen},
    )
    assert bad.status_code == 422
    assert (
        api.put(
            f"/api/v1/hats/{coord}/assignment", headers=h(qt), json={"owner_id": queen}
        ).status_code
        == 403
    )
    r = api.put(
        f"/api/v1/hats/{coord}/assignment", headers=h(f), json={"owner_id": queen, "backup_id": joy}
    ).json()
    assert r["owner_name"] == "Queen" and r["backup_name"] == "Joy"
    # Re-assigning on the same day updates in place.
    r2 = api.put(
        f"/api/v1/hats/{coord}/assignment", headers=h(f), json={"owner_id": joy, "backup_id": queen}
    ).json()
    assert r2["owner_name"] == "Joy"


def test_calendar_rules(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    abdul, at = staff(api, f, "Abdul")

    # Queen enters holidays and anyone's leave; Abdul cannot.
    assert (
        api.post(
            "/api/v1/availability/holidays",
            headers=h(qt),
            json={"day": "2027-01-01", "name": "New Year's Day"},
        ).status_code
        == 201
    )
    assert (
        api.post(
            "/api/v1/availability/holidays",
            headers=h(qt),
            json={"day": "2027-01-01", "name": "Again"},
        ).status_code
        == 409
    )
    assert (
        api.post(
            "/api/v1/availability/holidays",
            headers=h(at),
            json={"day": "2027-05-01", "name": "Workers' Day"},
        ).status_code
        == 403
    )
    assert len(api.get("/api/v1/availability/holidays?year=2027", headers=h(at)).json()) == 1
    names = {u["full_name"] for u in api.get("/api/v1/users/directory", headers=h(at)).json()}
    assert {"Queen", "Abdul", "Bimad"} <= names

    leave = {"user_id": abdul, "kind": "casual", "starts_on": "2027-01-06", "ends_on": "2027-01-06"}
    r = api.post("/api/v1/availability/leave", headers=h(qt), json=leave)
    assert r.status_code == 201 and r.json()["user_name"] == "Abdul"
    assert api.post("/api/v1/availability/leave", headers=h(qt), json=leave).status_code == 409
    bad = {**leave, "starts_on": "2027-01-10", "ends_on": "2027-01-11", "half_day": "morning"}
    assert api.post("/api/v1/availability/leave", headers=h(qt), json=bad).status_code == 422
    assert (
        api.post(
            "/api/v1/availability/leave",
            headers=h(at),
            json={**leave, "starts_on": "2027-02-01", "ends_on": "2027-02-01"},
        ).status_code
        == 403
    )

    # Abdul sees only his own leave; Queen sees everyone's.
    queen_leave = {
        "user_id": queen,
        "kind": "annual",
        "starts_on": "2027-03-01",
        "ends_on": "2027-03-05",
    }
    api.post("/api/v1/availability/leave", headers=h(f), json=queen_leave)
    assert len(api.get("/api/v1/availability/leave", headers=h(at)).json()) == 1
    assert len(api.get("/api/v1/availability/leave", headers=h(qt)).json()) == 2

    lid = r.json()["id"]
    assert (
        api.post(f"/api/v1/availability/leave/{lid}/cancel", headers=h(qt)).json()["status"]
        == "cancelled"
    )


def test_founder_leave_banner(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    _, at = staff(api, f, "Abdul")
    assert (
        api.post(
            "/api/v1/availability/founder-leave",
            headers=h(at),
            json={"starts_on": "2030-01-01", "ends_on": "2030-01-05"},
        ).status_code
        == 403
    )
    r = api.post(
        "/api/v1/availability/founder-leave",
        headers=h(f),
        json={"starts_on": "2030-01-01", "ends_on": "2030-01-05", "note": "Travel"},
    )
    assert r.status_code == 201
    shown = api.get("/api/v1/availability/founder-leave", headers=h(at)).json()
    assert shown[0]["note"] == "Travel"
    api.post(f"/api/v1/availability/founder-leave/{r.json()['id']}/cancel", headers=h(f))
    assert api.get("/api/v1/availability/founder-leave", headers=h(at)).json() == []


def test_create_and_archive_area(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    abdul, at = staff(api, f, "Abdul")
    body = {
        "name": "Digital marketing",
        "questions": ["Which campaigns ran yesterday, and results?"],
    }
    assert api.post("/api/v1/hats", headers=h(at), json=body).status_code == 403
    hat = api.post("/api/v1/hats", headers=h(f), json=body).json()
    assert hat["key"] == "digital_marketing"
    assert api.post("/api/v1/hats", headers=h(f), json=body).status_code == 409
    qs = api.put(
        f"/api/v1/hats/{hat['id']}/questions",
        headers=h(f),
        json={"questions": ["Leads from ads this week?", "Posts published yesterday?"]},
    ).json()
    assert api.get(f"/api/v1/hats/{hat['id']}/questions", headers=h(f)).json() == qs
    api.put(f"/api/v1/hats/{hat['id']}/assignment", headers=h(f), json={"owner_id": abdul})
    t = api.get("/api/v1/checkins/today", headers=h(at)).json()
    if t["status"] == "open":
        assert any(i["hat_name"] == "Digital marketing" for i in t["items"])
    api.patch(f"/api/v1/hats/{hat['id']}", headers=h(f), json={"archived": True})
    assert all(x["id"] != hat["id"] for x in api.get("/api/v1/hats", headers=h(f)).json())
