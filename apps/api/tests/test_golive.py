"""Sprint 9: import sheets, readiness and export."""

import pytest
from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff


def test_templates_and_dry_run_then_load(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, "2027-01-11T09:00:00+01:00")
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    joy, jt = staff(api, f, "Joy", is_knowledge_curator=True)
    abdul, at_ = staff(api, f, "Abdul")

    t = api.get("/api/v1/imports/templates/tasks", headers=h(at_))
    assert t.text.splitlines()[0].startswith("title,owner,area")

    # objectives first so tasks can link to them
    sheet = (
        "quarter,objective,owner,key_result,start,target,now,unit\n"
        "2027-Q1,Win 3 government clients,Abdul,Signed contracts,0,3,1,deals\n"
        "2027-q1,Win 3 government clients,Abdul,Meetings held,0,12,,meetings\n"
    )
    r = api.post(
        "/api/v1/imports", headers=h(f), json={"kind": "objectives", "csv": sheet, "commit": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["loaded"] == 2
    objs = api.get("/api/v1/objectives?quarter=2027-Q1", headers=h(f)).json()
    assert len(objs) == 1 and len(objs[0]["key_results"]) == 2

    bad = (
        "title,owner,area,due_on,priority,size,done_means,details,objective\n"
        "Send proposal,Abdul,sales,12/03/2027,high,medium,PDF sent,,Win 3 government clients\n"
        "Pay vendor,Nobody,finance,2027-02-30,normal,,,,\n"
        "x,Queen,,,,,,,\n"
    )
    r = api.post(
        "/api/v1/imports", headers=h(f), json={"kind": "tasks", "csv": bad, "commit": True}
    )
    res = r.json()
    assert res["loaded"] == 0 and [e["row"] for e in res["errors"]] == [3, 4]
    assert "no person called 'Nobody'" in res["errors"][0]["message"]
    good = bad.splitlines()[0] + "\n" + bad.splitlines()[1] + "\nPay vendor,Queen,finance,,,,,,\n"
    r = api.post("/api/v1/imports", headers=h(f), json={"kind": "tasks", "csv": good})
    assert r.json()["errors"] == [] and r.json()["loaded"] == 0  # dry run
    r = api.post(
        "/api/v1/imports", headers=h(f), json={"kind": "tasks", "csv": good, "commit": True}
    )
    assert r.json()["loaded"] == 2
    mine = api.get("/api/v1/tasks", headers=h(at_)).json()
    sent = next(x for x in mine if x["title"] == "Send proposal")
    assert sent["state"] == "assigned" and sent["due_on"] == "2027-03-12"
    assert sent["objective_title"] == "Win 3 government clients"
    assert sent["source"] == "import"

    # who may load what
    hol = "date,name\n2027-04-02,Good Friday\n2027-04-05,Easter Monday\n"
    assert (
        api.post(
            "/api/v1/imports", headers=h(at_), json={"kind": "holidays", "csv": hol, "commit": True}
        ).status_code
        == 403
    )
    r = api.post(
        "/api/v1/imports", headers=h(qt), json={"kind": "holidays", "csv": hol, "commit": True}
    )
    assert r.json()["loaded"] == 2
    leave = "person,kind,starts_on,ends_on,note\nAbdul,casual,2027-01-20,,Wedding\n"
    r = api.post(
        "/api/v1/imports", headers=h(qt), json={"kind": "leave", "csv": leave, "commit": True}
    )
    assert r.json()["loaded"] == 1

    kn = (
        "kind,title,body,what_happened,do_next_time,tags,area,review_on\n"
        "procedure,Invoice approval steps,Queen checks.,,,finance;invoices,finance,\n"
    )
    r = api.post(
        "/api/v1/imports", headers=h(jt), json={"kind": "knowledge", "csv": kn, "commit": True}
    )
    assert r.json()["loaded"] == 1
    sub = api.get("/api/v1/knowledge?status=submitted", headers=h(f)).json()
    assert sub[0]["tags"] == ["finance", "invoices"]

    r = api.post("/api/v1/imports", headers=h(f), json={"kind": "holidays", "csv": "day,name\n"})
    assert r.status_code == 422


def test_readiness_and_export(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    staff(api, f, "Queen", is_coordinator=True)
    r = api.get("/api/v1/readiness", headers=h(f)).json()
    checks = {c["key"]: c for c in r["checks"]}
    assert r["ready"] is False
    assert checks["coordinator"]["ok"] is True
    assert checks["curator"]["ok"] is False
    assert checks["staff"]["ok"] is False
    e = api.get("/api/v1/export", headers=h(f))
    assert e.status_code == 200
    assert "attachment" in e.headers["content-disposition"]
    data = e.json()
    assert len(data["tables"]["core.users"]) == 2
