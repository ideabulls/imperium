from typing import Any

from fastapi.testclient import TestClient

from tests.fake_auth import TOTP_CODE

FOUNDER = {"full_name": "Bimad", "email": "bimad@example.com", "password": "Strong2027pass"}


def h(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def founder_session(api: TestClient) -> dict[str, Any]:
    """Set up the founder and pass two-factor; returns the aal2 session."""
    s = api.post("/api/v1/auth/setup", json=FOUNDER).json()
    assert s["next_step"] == "mfa_enroll"
    enr = api.post("/api/v1/auth/mfa/enroll", headers=h(s["access_token"])).json()
    s2 = api.post(
        "/api/v1/auth/mfa/verify",
        headers=h(s["access_token"]),
        json={"factor_id": enr["factor_id"], "code": TOTP_CODE},
    ).json()
    assert s2["next_step"] == "done"
    return s2


def test_setup_runs_once(api: TestClient) -> None:
    assert api.get("/api/v1/auth/setup").json() == {"needs_setup": True}
    founder_session(api)
    assert api.get("/api/v1/auth/setup").json() == {"needs_setup": False}
    again = api.post("/api/v1/auth/setup", json={**FOUNDER, "email": "x@example.com"})
    assert again.status_code == 409


def test_founder_needs_two_factor_for_founder_endpoints(api: TestClient) -> None:
    s = api.post("/api/v1/auth/setup", json=FOUNDER).json()
    r = api.get("/api/v1/users", headers=h(s["access_token"]))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_required"
    # Second sign-in after enrolment asks for a code, not enrolment.
    enr = api.post("/api/v1/auth/mfa/enroll", headers=h(s["access_token"])).json()
    bad = api.post(
        "/api/v1/auth/mfa/verify",
        headers=h(s["access_token"]),
        json={"factor_id": enr["factor_id"], "code": "000000"},
    )
    assert bad.status_code == 400
    api.post(
        "/api/v1/auth/mfa/verify",
        headers=h(s["access_token"]),
        json={"factor_id": enr["factor_id"], "code": TOTP_CODE},
    )
    s3 = api.post(
        "/api/v1/auth/sign-in", json={"email": FOUNDER["email"], "password": FOUNDER["password"]}
    ).json()
    assert s3["next_step"] == "mfa_verify"
    assert s3["mfa_factor_id"] == enr["factor_id"]


def test_staff_account_lifecycle(api: TestClient) -> None:
    f = founder_session(api)
    created = api.post(
        "/api/v1/users",
        headers=h(f["access_token"]),
        json={"full_name": "Queen", "email": "Queen@Example.com", "is_coordinator": True},
    )
    assert created.status_code == 201
    temp = created.json()["temporary_password"]
    queen_id = created.json()["user"]["id"]
    assert created.json()["user"]["must_change_password"] is True

    # Temporary password: signed in, but everything else waits for a new password.
    q = api.post(
        "/api/v1/auth/sign-in", json={"email": "queen@example.com", "password": temp}
    ).json()
    assert q["next_step"] == "change_password"
    assert api.get("/api/v1/users", headers=h(q["access_token"])).status_code == 403
    weak = api.post(
        "/api/v1/auth/password",
        headers=h(q["access_token"]),
        json={"current_password": temp, "new_password": "short"},
    )
    assert weak.status_code == 422
    ok = api.post(
        "/api/v1/auth/password",
        headers=h(q["access_token"]),
        json={"current_password": temp, "new_password": "QueenNew2027"},
    )
    assert ok.status_code == 204
    q2 = api.post(
        "/api/v1/auth/sign-in", json={"email": "queen@example.com", "password": "QueenNew2027"}
    ).json()
    assert q2["next_step"] == "done" and q2["user"]["is_coordinator"] is True

    # Staff cannot manage users.
    assert api.get("/api/v1/users", headers=h(q2["access_token"])).status_code == 403

    # Duplicate email refused.
    dup = api.post(
        "/api/v1/users",
        headers=h(f["access_token"]),
        json={"full_name": "Q2", "email": "queen@example.com"},
    )
    assert dup.status_code == 409

    # Reset, deactivate, reactivate.
    reset = api.post(f"/api/v1/users/{queen_id}/reset-password", headers=h(f["access_token"]))
    assert reset.json()["user"]["must_change_password"] is True
    d = api.post(f"/api/v1/users/{queen_id}/deactivate", headers=h(f["access_token"]))
    assert d.json()["status"] == "deactivated"
    blocked = api.post(
        "/api/v1/auth/sign-in",
        json={"email": "queen@example.com", "password": reset.json()["temporary_password"]},
    )
    assert blocked.status_code in (401, 403)
    assert api.get("/api/v1/auth/me", headers=h(q2["access_token"])).status_code == 403
    r = api.post(f"/api/v1/users/{queen_id}/reactivate", headers=h(f["access_token"]))
    assert r.json()["status"] == "active"

    # Every step is in the audit log, and the chain verifies.
    audit = api.get("/api/v1/audit?verify=true&limit=200", headers=h(f["access_token"])).json()
    actions = {e["action"] for e in audit["items"]}
    assert {
        "setup.founder_created",
        "user.created",
        "auth.password_changed",
        "user.password_reset",
        "user.deactivated",
        "user.reactivated",
        "auth.two_factor_enabled",
    } <= actions
    assert audit["chain_ok"] is True


def test_lockout_after_five_failures(api: TestClient) -> None:
    founder_session(api)
    for _ in range(5):
        r = api.post("/api/v1/auth/sign-in", json={"email": FOUNDER["email"], "password": "wrong"})
        assert r.status_code == 401
    locked = api.post(
        "/api/v1/auth/sign-in", json={"email": FOUNDER["email"], "password": FOUNDER["password"]}
    )
    assert locked.status_code == 423


def test_requests_without_token_are_refused(api: TestClient) -> None:
    assert api.get("/api/v1/auth/me").status_code == 401
    assert api.get("/api/v1/users", headers=h("not-a-token")).status_code == 401
