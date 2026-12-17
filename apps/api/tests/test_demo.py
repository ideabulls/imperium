"""Demo data loads and is removed without touching real records."""

from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_hats_availability import staff


def test_demo_load_and_clear(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    assert api.post("/api/v1/demo/load", headers=h(f)).status_code == 409  # no staff yet
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    abdul, at_ = staff(api, f, "Abdul")
    joy, jt = staff(api, f, "Joy", is_knowledge_curator=True)
    assert api.post("/api/v1/demo/load", headers=h(at_)).status_code == 403

    r = api.post("/api/v1/demo/load", headers=h(f))
    assert r.status_code == 200, r.text
    assert r.json()["records"] > 20
    assert api.post("/api/v1/demo/load", headers=h(f)).status_code == 409

    tasks = api.get("/api/v1/tasks", headers=h(at_)).json()
    assert tasks and all(t["title"].startswith("[Demo]") for t in tasks)
    objs = api.get("/api/v1/objectives", headers=h(f)).json()
    gov = next(o for o in objs if "government" in o["title"])
    assert len(api.get("/api/v1/queue", headers=h(f)).json()) == 2
    assert api.get("/api/v1/meetings", headers=h(f)).json()[0]["actions"]

    # real work done during training that links to demo records survives the removal
    real = api.post(
        "/api/v1/tasks",
        headers=h(f),
        json={"title": "Real task", "owner_id": abdul, "objective_id": gov["id"]},
    ).json()
    demo_task = tasks[0]["id"]
    api.post(f"/api/v1/tasks/{demo_task}/actions", headers=h(at_), json={"action": "acknowledge"})
    sugg = api.get("/api/v1/meetings", headers=h(f)).json()[0]["actions"][0]["task_id"]
    api.post(f"/api/v1/tasks/{sugg}/actions", headers=h(f), json={"action": "approve"})
    draft = api.get("/api/v1/queue", headers=h(f)).json()[0]["id"]
    assert (
        api.post(
            f"/api/v1/queue/{draft}/decide", headers=h(f), json={"decision": "approve"}
        ).status_code
        == 200
    )
    api.post("/api/v1/hub", headers=h(jt), json={"title": "Real post", "body": "Real body"})

    r = api.post("/api/v1/demo/clear", headers=h(f))
    assert r.status_code == 200, r.text
    assert r.json()["removed"] > 20
    left = api.get("/api/v1/tasks", headers=h(at_)).json()
    assert [t["title"] for t in left] == ["Real task"]
    assert api.get(f"/api/v1/tasks/{real['id']}", headers=h(f)).json()["objective_id"] is None
    assert api.get("/api/v1/objectives", headers=h(f)).json() == []
    assert [p["title"] for p in api.get("/api/v1/hub", headers=h(jt)).json()] == ["Real post"]
    assert api.get("/api/v1/demo", headers=h(f)).json() == {"records": 0}
    # can load again afterwards
    assert api.post("/api/v1/demo/load", headers=h(f)).status_code == 200
