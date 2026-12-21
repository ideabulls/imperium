"""Maturity Monitor part 2: the Saturday report and the six measures."""

import json
from datetime import datetime
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.modules.learning.engine import last_full_week, week_start_of
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_dailylog import sql
from tests.test_hats_availability import staff

URL = "/api/v1/reports/learning"


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s + "+01:00")


def run_sql(database: str, *steps: tuple[Any, ...]) -> None:
    async def go(conn: asyncpg.Connection) -> None:
        for q, *args in steps:
            await conn.execute(q, *args)

    sql(database, go)


def unit(kind: str, title: str, approved: str) -> tuple[Any, ...]:
    return (
        """insert into knowledge.units (kind, title, body, status, approved_at)
           values ($1, $2, 'The text', 'approved', $3)""",
        kind,
        title,
        ts(approved),
    )


def decided(
    when: str,
    status: str = "approved",
    mistake: str | None = None,
    repeat: bool = False,
    who: str | None = None,
) -> tuple[Any, ...]:
    return (
        """insert into ai.drafts (capability_key, subject_user_id, title, body, edited_body,
               status, mistake_type, repeats_mistake, decided_at, created_at)
           values ('instruction.item', $1::uuid, 'Daily Instructions line',
                   '{"text": "Call the bank"}', $2::jsonb, $3::ai.draft_status, $4, $5, $6, $6)""",
        who,
        json.dumps({"text": "Call by noon"}) if status == "edited_approved" else None,
        status,
        mistake,
        repeat,
        ts(when),
    )


def measures(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["key"]: m for m in page["report"]["measures"]}


def items(page: dict[str, Any], key: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = next(
        s["items"] for s in page["report"]["sections"] if s["key"] == key
    )
    return found


def test_weeks_run_saturday_to_friday() -> None:
    from datetime import date

    sat = date(2027, 1, 16)
    assert week_start_of(sat) == sat and week_start_of(date(2027, 1, 22)) == sat
    assert last_full_week(date(2027, 1, 23)) == sat  # the Saturday job covers the week before
    assert last_full_week(date(2027, 1, 22)) == date(2027, 1, 9)


def test_report_covers_the_week_and_invents_nothing(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    at(monkeypatch, "2027-01-23T07:30:00")
    assert api.get(URL, headers=h(at_)).status_code == 403
    page = api.get(URL, headers=h(f)).json()
    assert page["week_start"] == "2027-01-16" and page["report"] is None

    # An empty week: every section is empty and only growth has a (zero) result.
    page = api.post(f"{URL}/run", headers=h(f)).json()
    assert len(page["report"]["sections"]) == 9
    assert all(not s["items"] for s in page["report"]["sections"])
    m = measures(page)
    assert m["growth"]["value"] == "0" and m["growth"]["status"] == "ok"
    for k in ("coverage", "accuracy", "corrections", "decisions", "impact"):
        assert m[k]["value"] == "Insufficient Evidence" and m[k]["need"], k
        assert m[k]["trend"][-1]["number"] is None

    run_sql(
        database,
        unit("fact", "On Friday night", "2027-01-15T23:59:00"),  # the week before
        unit("fact", "On Saturday morning", "2027-01-16T00:01:00"),
        unit("lesson", "Visit before quoting", "2027-01-22T23:59:00"),
        unit("fact", "On the next Saturday", "2027-01-23T00:01:00"),
        (
            """insert into knowledge.hub_posts (author_id, kind, title, body, created_at)
               values ($1::uuid, 'experience', 'Site visit', 'Bring boots', $2),
                      ($1::uuid, 'happening', 'Power cut', 'Two hours', $2)""",
            abdul,
            ts("2027-01-20T10:00:00"),
        ),
        (
            """insert into work.daily_logs (user_id, day, status, did, blocked, learned,
                   submitted_at)
               values ($1::uuid, '2027-01-19', 'on_time', 'x', 'none',
                       'Clients pay on Fridays', $2),
                      ($1::uuid, '2027-01-20', 'on_time', 'x', 'none', 'Nothing.', $2)""",
            abdul,
            ts("2027-01-20T17:00:00"),
        ),
        (
            """insert into knowledge.gaps (question, status, created_at, closed_at, unit_id)
               values ('Who audits us?', 'open', $1, null, null),
                      ('Where is the archive?', 'filled', $1, $2,
                       (select id from knowledge.units where title = 'On Saturday morning'))""",
            ts("2027-01-17T10:00:00"),
            ts("2027-01-21T10:00:00"),
        ),
        decided("2027-01-20T11:00:00"),
        decided("2027-01-20T11:00:00", "edited_approved", "wrong_priority", True, abdul),
    )
    page = api.post(f"{URL}/run", headers=h(f)).json()
    assert [i["text"] for i in items(page, "facts")] == ["On Saturday morning (fact)"]
    assert [i["text"] for i in items(page, "lessons")] == ["Visit before quoting"]
    assert [i["text"] for i in items(page, "experiences")] == [
        "Abdul: Site visit",
        "Abdul learned: Clients pay on Fridays",
    ]
    assert items(page, "gaps_filled")[0]["detail"] == "Filled by: On Saturday morning"
    assert [i["text"] for i in items(page, "gaps_open")] == ["Who audits us?"]
    fix = items(page, "corrections")[0]
    assert "for Abdul (wrong priority or timing)" in fix["text"]
    assert fix["detail"] == "Imperium wrote: Call the bank\nYou changed it to: Call by noon"
    assert len(items(page, "repeats")) == 1
    m = measures(page)
    assert m["growth"]["value"] == "+2" and "1 knowledge gap" in m["growth"]["detail"]
    assert "1 opened" not in m["coverage"]["detail"] and "1 still open" in m["coverage"]["detail"]
    assert "Typical time to fill: 4 days" in m["coverage"]["detail"]
    assert page["report"]["agreement"] == {"unchanged": 1, "edited": 1, "rejected": 0}

    # A question goes out only when Bimad sends it, as an ordinary follow-up.
    q = items(page, "ask")[0]
    assert q["text"] == "Who audits us?" and q["asked_of"] is None
    api.post("/api/v1/followups", headers=h(f), json={"user_id": abdul, "question": q["text"]})
    assert items(api.get(URL, headers=h(f)).json(), "ask")[0]["asked_of"] == "Abdul"


def test_correction_learning_needs_five_comparable_situations(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = founder_session(api)["access_token"]
    abdul, _ = staff(api, f, "Abdul")
    joy, _ = staff(api, f, "Joy")
    at(monkeypatch, "2027-01-23T07:30:00")
    run_sql(
        database,
        decided("2027-01-11T11:00:00", "rejected", "wrong_fact", who=abdul),  # the first mistake
        decided("2027-01-11T12:00:00", "rejected", "wording", who=joy),
        decided("2027-01-12T11:00:00", who=joy),  # wording is not a mistake: nothing to compare
        *[decided(f"2027-01-1{d}T11:00:00", who=abdul) for d in (2, 3, 4)],
    )
    m = measures(api.post(f"{URL}/run", headers=h(f)).json())["corrections"]
    assert m["status"] == "insufficient" and m["need"].startswith("3 of 5")
    run_sql(
        database,
        decided("2027-01-18T11:00:00", "rejected", "wrong_fact", True, abdul),
        decided("2027-01-19T11:00:00", "rejected", "wrong_person", False, abdul),
    )
    m = measures(api.post(f"{URL}/run", headers=h(f)).json())["corrections"]
    assert m["value"] == "4 of 5" and m["trend"][-1]["number"] == 80 and len(m["records"]) == 1


def test_decision_quality_and_impact(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = founder_session(api)["access_token"]
    abdul, _ = staff(api, f, "Abdul")
    at(monkeypatch, "2027-01-23T07:30:00")
    day = ts("2027-01-20T10:00:00")
    task = """with d as (insert into ai.drafts (capability_key, title, body)
                values ('task.from_log', 'x', '{}') returning id)
              insert into work.tasks (title, owner_id, state, proof, source_draft_id, helped,
                  verified_at)
              select 'Rec', $1::uuid, 'verified', 'p', d.id, $2, $3 from d"""
    run_sql(
        database,
        *[(task, abdul, v, day) for v in ["yes"] * 6 + ["no"] * 2 + ["too_early"] * 3],
        (
            """insert into work.tasks (title, owner_id, state, proof, verified_at)
               values ('Not a recommendation', $1::uuid, 'verified', 'p', $2)""",
            abdul,
            day,
        ),
    )
    m = measures(api.post(f"{URL}/run", headers=h(f)).json())
    assert m["decisions"]["need"].startswith("8 of 10")
    ini = """insert into work.initiatives (title, category, objective_id, lead_id, justification,
                 benefit_amount, benefit_currency, starts_on, review_on, ends_on, status, closed_at,
                 outcome_note, actual_benefit_amount, actual_benefit_currency,
                 actual_benefit_evidence, imperium_share)
             values ($1, 'new_business', (select id from work.objectives limit 1), $2::uuid, 'why',
                 5000, 'NGN', '2027-01-01', '2027-01-10', '2027-01-20', $3, $4, 'done', $5::int,
                 'NGN', 'Invoice 1', 'partly')"""
    run_sql(
        database,
        ("insert into work.objectives (quarter, title) values ('2027-Q1', 'Grow')",),
        (ini, "Hotels", abdul, "succeeded", day, 3000),
        (
            """insert into work.key_results (objective_id, title, start_value, current_value,
                   target_value, initiative_id)
               select objective_id, 'Hotel accounts', 0, 2, 3, id from work.initiatives""",
        ),
        (ini.replace("'NGN', 'Invoice 1'", "null, null"), "Schools", abdul, "stopped", day, None),
    )
    m = measures(api.post(f"{URL}/run", headers=h(f)).json())
    assert m["decisions"]["value"] == "7 of 10" and m["decisions"]["trend"][-1]["number"] == 70
    assert m["impact"]["value"] == "1 with an actual figure"
    hotels = next(r for r in m["impact"]["records"] if "Hotels" in r["text"])
    assert "actual NGN 3,000" in hotels["text"] and "Estimated: NGN 5,000" in hotels["detail"]
    assert "Observed: Hotel accounts 0 to 2" in hotels["detail"]
    assert "Due to Imperium: part of it" in hotels["detail"]


def test_baseline_trend_and_week_so_far(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = founder_session(api)["access_token"]
    run_sql(
        database,
        *[unit("fact", f"Fact {i}", "2027-01-19T10:00:00") for i in range(5)],
        unit("fact", "Later", "2027-02-23T10:00:00"),
    )
    for sat in ("2027-01-23", "2027-01-30", "2027-02-06", "2027-02-13", "2027-02-20"):
        at(monkeypatch, f"{sat}T07:30:00")
        page = api.post(f"{URL}/run", headers=h(f)).json()
    # Five whole weeks hold days 1 to 30, so the last of these Saturdays has the baseline.
    assert page["baseline_from"] == "2027-01-18" and page["baseline_to"] == "2027-02-19"
    g = measures(page)["growth"]
    assert g["baseline"] == 1.0 and [p["number"] for p in g["trend"]] == [5, 0, 0, 0, 0]

    at(monkeypatch, "2027-02-24T09:00:00")
    page = api.post(f"{URL}/run?week=2027-02-24", headers=h(f)).json()
    assert page["week_start"] == "2027-02-20" and page["report"]["partial"]
    g = measures(page)["growth"]
    assert g["value"] == "+1" and len(g["trend"]) == 5  # an unfinished week is not in the trend
    assert api.post(f"{URL}/run?week=2027-03-01", headers=h(f)).status_code == 422


def test_saturday_job(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    head = {"x-tick-secret": "test-tick-secret"}
    at(monkeypatch, "2027-01-23T07:31:00")
    api.post("/internal/tick", headers=head)
    page = api.get(URL, headers=h(f)).json()
    assert page["weeks"] == ["2027-01-16"] and not page["report"]["partial"]
    notes = api.get("/api/v1/notifications", headers=h(f)).json()["items"]
    assert sum(n["kind"] == "report.learning" for n in notes) == 1
