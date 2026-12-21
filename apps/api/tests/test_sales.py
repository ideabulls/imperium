"""Sales Intelligence: evidence checks, scoring, research, approval, JoyV push."""

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.sales import crm, engine
from app.modules.sales.models import Research, domain_of, name_key
from app.modules.sales.scoring import check, score
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff

TODAY = date(2027, 1, 12)


def research(today: date, **over: Any) -> Research:
    recent = (today - timedelta(days=20)).isoformat()
    data: dict[str, Any] = {
        "company_name": "Lagos Cement Plc",
        "website": "https://www.lagoscement.com",
        "industry": "Manufacturing",
        "industry_fit": "target",
        "location": "Lagos and Ogun",
        "profile": "Cement maker with three plants.",
        "scale_band": "large",
        "sites_band": "several",
        "findings": [
            {
                "claim": "Listed on the Nigerian Exchange with 2,400 staff",
                "kind": "scale",
                "signal_type": "none",
                "url": "https://lagoscement.com/annual-report",
                "source_title": "Annual report",
                "published_on": "2026-04",
                "label": "fact",
            },
            {
                "claim": "Opening a new warehouse in Ibadan",
                "kind": "signal",
                "signal_type": "expansion",
                "url": "https://news.example.ng/lagos-cement-ibadan",
                "source_title": "News",
                "published_on": recent,
                "label": "fact",
            },
            {
                "claim": "Tender for an access control system at the Ewekoro plant",
                "kind": "signal",
                "signal_type": "tender",
                "url": "https://tenders.example.gov.ng/123",
                "source_title": "Tender notice",
                "published_on": recent,
                "label": "fact",
            },
            {
                "claim": "Probably runs an old ERP",
                "kind": "technology",
                "signal_type": "none",
                "url": "",
                "source_title": "",
                "published_on": "",
                "label": "assumption",
            },
        ],
        "needs": [
            {
                "need": "Access control at Ewekoro",
                "product": "Access Control and Security",
                "strength": "strong",
                "evidence_urls": ["https://tenders.example.gov.ng/123"],
            },
            {
                "need": "Visitor management at new warehouse",
                "product": "Visitor Management",
                "strength": "possible",
                "evidence_urls": ["https://news.example.ng/lagos-cement-ibadan"],
            },
            {
                "need": "ERP upgrade",
                "product": "ERP",
                "strength": "possible",
                "evidence_urls": ["https://made-up.example"],
            },
        ],
        "contacts": [
            {
                "name": "Ada Obi",
                "title": "Head of Security",
                "channel": "none",
                "value": "",
                "source_url": "https://lagoscement.com/leadership",
            },
            {
                "name": "Tunde Bello",
                "title": "CIO",
                "channel": "email",
                "value": "tunde.bello@lagoscement.com",
                "source_url": "",
            },
            {
                "name": "",
                "title": "",
                "channel": "phone",
                "value": "+234 1 000 0000",
                "source_url": "https://lagoscement.com/contact",
            },
        ],
        "next_action": "Ask for the tender documents",
        "unverified_notes": "CIO name from a single blog post",
    }
    data.update(over)
    return Research.model_validate(data)


def test_names_and_domains() -> None:
    assert name_key("Dangote Cement Plc") == name_key("DANGOTE CEMENT")
    assert domain_of("https://www.Acme.com.ng/about") == "acme.com.ng"
    assert domain_of("acme.com") == "acme.com" and domain_of("") is None


def test_checks_drop_unsourced_and_never_keep_a_guessed_email() -> None:
    c = check(research(TODAY), TODAY)
    assert len(c["findings"]) == 3  # the assumption without a URL is dropped
    assert [n["product"] for n in c["needs"]] == [
        "Access Control and Security",
        "Visitor Management",
    ]
    tunde = next(k for k in c["contacts"] if k["name"] == "Tunde Bello")
    assert tunde["value"] is None and tunde["verification"] == "unverified"
    ada = next(k for k in c["contacts"] if k["name"] == "Ada Obi")
    assert ada["verification"] == "verified"
    assert any("Email without a source" in d for d in c["dropped"])


def test_scores_follow_the_rules() -> None:
    r = research(TODAY)
    c = check(r, TODAY)
    fields = {
        "industry": r.industry,
        "industry_fit": "target",
        "scale_band": "large",
        "sites_band": "several",
    }
    s = score(fields, c["findings"], c["needs"], c["contacts"], TODAY)
    # Fit: 25 + 20 + 12 + (8+4) + 15 = 84; Intent: tender 35 + expansion 25 + recency 10 = 70
    assert (s["fit"], s["intent"]) == (84, 70)
    assert s["combined"] == round(0.6 * 84 + 0.4 * 70) and s["priority"] == "A"
    # A profile alone is not intent, and stale signals do not count.
    old = check(research(TODAY - timedelta(days=400)), TODAY)
    s2 = score(fields, old["findings"], old["needs"], old["contacts"], TODAY)
    assert s2["intent"] == 0 and s2["priority"] == "C"
    assert any("not intent" in f for f in s2["flags"])


class FakeMessages:
    def __init__(self, out: Research) -> None:
        self.out = out
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kw: Any) -> Any:
        self.calls.append(kw)
        return SimpleNamespace(
            parsed_output=self.out,
            stop_reason="end_turn",
            model="claude-opus-5-5",
            container=None,
            content=[],
            usage=SimpleNamespace(
                input_tokens=50_000,
                output_tokens=4_000,
                server_tool_use=SimpleNamespace(web_search_requests=8),
            ),
        )


def fake_claude(monkeypatch: pytest.MonkeyPatch, out: Research) -> FakeMessages:
    msgs = FakeMessages(out)

    class FakeClient:
        def __init__(self, **_: Any) -> None:
            self.beta = SimpleNamespace(messages=msgs)

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway.anthropic, "AsyncAnthropic", FakeClient)
    return msgs


def test_research_approve_push_validate(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    joy, joy_t = staff(api, f, "Joy")
    abdul, _ = staff(api, f, "Abdul")
    at(monkeypatch, "2027-01-12T10:00:00")
    msgs = fake_claude(monkeypatch, research(TODAY))

    r = api.post(
        "/api/v1/sales/companies",
        headers=h(joy_t),
        json={
            "name": "Lagos Cement Plc",
            "website": "lagoscement.com",
            "industry": "Manufacturing",
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    dup = api.post("/api/v1/sales/companies", headers=h(f), json={"name": "LAGOS CEMENT"})
    assert dup.status_code == 409 and "already known" in dup.json()["error"]["message"]

    assert api.post(f"/api/v1/sales/companies/{cid}/research", headers=h(f)).status_code == 202
    call = msgs.calls[0]
    assert {t["name"] for t in call["tools"]} == {"web_search", "web_fetch"}
    assert "Lagos Cement Plc" in call["messages"][0]["content"]

    c = api.get(f"/api/v1/sales/companies/{cid}", headers=h(joy_t)).json()
    assert c["status"] == "pending_approval" and c["priority"] == "A"
    assert len(c["evidence"]) == 3 and c["runs"][0]["cost_usd"] == pytest.approx(0.36)
    assert {x["factor"] for x in c["score_detail"]["detail"]} >= {"Tender", "Reachability"}

    q = api.get("/api/v1/queue", headers=h(f)).json()
    d = next(x for x in q if x["capability_key"] == "sales.prospect")
    assert d["risk"] == "low" and d["review_window"] == 3 and "Priority A" in d["body"]["text"]
    ok = api.post("/api/v1/queue/batch-approve", headers=h(f), json={"ids": [d["id"]]})
    assert ok.status_code == 200
    assert api.get(f"/api/v1/sales/companies/{cid}", headers=h(f)).json()["status"] == "approved"

    sent: list[list[dict[str, Any]]] = []

    async def fake_bulk(records: list[dict[str, Any]]) -> dict[str, Any]:
        sent.append(records)
        return {"inserted": len(records), "skipped": 0, "duplicates": 0, "duplicateNames": []}

    monkeypatch.setattr(crm, "insert_each", fake_bulk)
    monkeypatch.setattr(crm, "configured", lambda: True)
    # Push is off until Bimad turns it on.
    api.post("/api/v1/sales/push", headers=h(f))
    assert not sent
    api.put("/api/v1/sales/settings", headers=h(f), json={"push_enabled": True})
    api.post("/api/v1/sales/push", headers=h(f))
    rec = sent[0][0]
    assert rec["name"] == "Lagos Cement Plc" and rec["country"] == "Nigeria"
    assert rec["contactPerson"] == "Ada Obi" and rec["email"] == ""
    assert rec["tags"] == ["sales-intelligence", "priority-a", "to-validate"]
    assert "consentSource" not in rec and "Fit 84" in rec["notes"]
    research_col = rec["imperiumResearch"]
    assert isinstance(research_col, str) and "Source: Imperium" in research_col
    assert "https://tenders.example.gov.ng/123" in research_col
    assert "[fact/tender]" in research_col and "Ada Obi" in research_col
    c = api.get(f"/api/v1/sales/companies/{cid}", headers=h(f)).json()
    assert c["status"] == "pushed"
    tasks = api.get("/api/v1/tasks?scope=all", headers=h(f)).json()
    titles = {(t["owner_id"], t["title"]) for t in tasks}
    assert (joy, "Validate 1 Sales Intelligence record(s) in the CRM pool") in titles
    assert (abdul, "Review prospect and plan outreach: Lagos Cement Plc") in titles

    assert api.post(f"/api/v1/sales/companies/{cid}/validated", headers=h(joy_t)).status_code == 200
    s = api.get("/api/v1/sales/summary", headers=h(f)).json()
    assert s["summary"]["by_status"] == {"validated": 1}
    assert s["month_spent_usd"] == pytest.approx(0.36)
    brief = api.get("/api/v1/brief", headers=h(f)).json()
    assert brief["sales"]["by_status"] == {"validated": 1}


def test_rejection_and_do_not_contact(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    at(monkeypatch, "2027-01-12T10:00:00")
    fake_claude(monkeypatch, research(TODAY))
    cid = api.post(
        "/api/v1/sales/companies", headers=h(f), json={"name": "Lagos Cement Plc"}
    ).json()["id"]
    api.post(f"/api/v1/sales/companies/{cid}/research", headers=h(f))
    d = next(x for x in api.get("/api/v1/queue", headers=h(f)).json())
    r = api.post(
        f"/api/v1/queue/{d['id']}/decide",
        headers=h(f),
        json={
            "decision": "reject",
            "reason": "Existing customer",
            "mistake_type": "wrong_fact",
        },
    )
    assert r.status_code == 200
    c = api.get(f"/api/v1/sales/companies/{cid}", headers=h(f)).json()
    assert c["status"] == "rejected" and c["reject_reason"] == "Existing customer"

    other = api.post(
        "/api/v1/sales/companies",
        headers=h(f),
        json={"name": "Port Logistics Ltd", "website": "portlog.ng"},
    ).json()["id"]
    r = api.post(
        "/api/v1/sales/do-not-contact",
        headers=h(f),
        json={"label": "Port Logistics", "website": "https://portlog.ng", "reason": "Asked us"},
    )
    assert r.json()["companies_stopped"] == 1
    c = api.get(f"/api/v1/sales/companies/{other}", headers=h(f)).json()
    assert c["status"] == "do_not_contact"
    again = api.post("/api/v1/sales/companies", headers=h(f), json={"name": "Port Logistics"})
    assert again.status_code == 409 and "do-not-contact" in again.json()["error"]["message"]

    pool = api.post(
        "/api/v1/sales/pool-import",
        headers=h(f),
        json={"csv": "Name,Email\nKano Mills Ltd,info@kanomills.ng\nLagos Cement,\n"},
    ).json()
    assert pool == {"added": 1, "already_known": 1}


def test_sales_budget_cap(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import db

    async def go() -> str:
        await db.open_pool(database)
        try:
            conn = await asyncpg.connect(database)
            await conn.execute(
                """insert into ops.cost_daily (day, capability_key, model, runs, input_tokens,
                       output_tokens, cost_usd_micros)
                   values ((now() at time zone 'Africa/Lagos')::date, 'sales.research',
                           'claude-opus-5-5', 1, 0, 0, 35000000)"""
            )
            await conn.close()
            try:
                await gateway.research("sales.research", "s", "p", Research)
            except gateway.AIRefused as e:
                return e.result
            return "ran"
        finally:
            await db.close_pool()

    monkeypatch.setattr(gateway, "live", lambda: True)
    assert asyncio.run(go()) == "refused_budget"


def test_overnight_batch(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import db

    at(monkeypatch, "2027-01-12T18:30:00")
    payload = research(TODAY).model_dump_json()
    submitted: list[Any] = []

    class FakeBatches:
        async def create(self, requests: list[dict[str, Any]]) -> Any:
            submitted.extend(requests)
            return SimpleNamespace(id="msgbatch_1")

        async def retrieve(self, _: str) -> Any:
            return SimpleNamespace(processing_status="ended")

        async def results(self, _: str) -> Any:
            async def gen() -> Any:
                for r in submitted:
                    msg = SimpleNamespace(
                        model="claude-opus-5-5",
                        stop_reason="end_turn",
                        content=[SimpleNamespace(type="text", text=payload)],
                        usage=SimpleNamespace(
                            input_tokens=50_000,
                            output_tokens=4_000,
                            server_tool_use=SimpleNamespace(web_search_requests=8),
                        ),
                    )
                    yield SimpleNamespace(
                        custom_id=r["custom_id"],
                        result=SimpleNamespace(type="succeeded", message=msg),
                    )

            return gen()

    class FakeClient:
        def __init__(self, **_: Any) -> None:
            self.beta = SimpleNamespace(messages=SimpleNamespace(batches=FakeBatches()))

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway.anthropic, "AsyncAnthropic", FakeClient)

    async def go() -> tuple[str, str, Any]:
        await db.open_pool(database)
        try:
            off = await engine.run_daily_research(TODAY)
            async with db.transaction() as conn:
                await conn.execute(
                    "update core.settings set value = 'true' where key = 'sales_intel_enabled'"
                )
                await engine.add_company(conn, "Lagos Cement Plc", "lagoscement.com")
            sent = await engine.run_daily_research(TODAY)
            got = await engine.collect_and_push(TODAY)
            async with db.connection() as conn:
                row = await conn.fetchrow("select status, priority from sales.companies")
                cost = await conn.fetchval("select cost_usd_micros from sales.research_runs")
            return off, sent + " | " + got, (row["status"], row["priority"], cost)
        finally:
            await db.close_pool()

    off, notes, (status, priority, cost) = asyncio.run(go())
    assert off == "sales intelligence is off"
    assert "1 companies sent for overnight research" in notes and "push is off" in notes
    assert submitted[0]["params"]["output_config"]["format"]["type"] == "json_schema"
    assert status == "pending_approval" and priority == "A"
    assert cost == 220_000  # tokens at half price (0.14) + 8 searches (0.08)


def test_manual_approve_any_priority(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    at(monkeypatch, "2027-01-12T10:00:00")
    fake_claude(monkeypatch, research(TODAY - timedelta(days=400)))  # scores C
    cid = api.post(
        "/api/v1/sales/companies", headers=h(f), json={"name": "Godrej Nigeria Ltd"}
    ).json()["id"]
    early = api.post(f"/api/v1/sales/companies/{cid}/approve", headers=h(f))
    api.post(f"/api/v1/sales/companies/{cid}/research", headers=h(f))
    c = api.get(f"/api/v1/sales/companies/{cid}", headers=h(f)).json()
    assert early.status_code == 409 and c["status"] == "researched" and c["priority"] == "C"
    r = api.post(f"/api/v1/sales/companies/{cid}/approve", headers=h(f))
    assert r.status_code == 200 and r.json()["status"] == "approved"
    # A company already pushed can be sent again (after its CRM record was deleted).
    monkeypatch.setattr(crm, "configured", lambda: True)

    async def fake_bulk(records: list[dict[str, Any]]) -> dict[str, Any]:
        return {"inserted": 1, "skipped": 0, "duplicates": 0, "duplicateNames": []}

    monkeypatch.setattr(crm, "insert_each", fake_bulk)
    api.put("/api/v1/sales/settings", headers=h(f), json={"push_enabled": True})
    api.post("/api/v1/sales/push", headers=h(f))
    assert api.get(f"/api/v1/sales/companies/{cid}", headers=h(f)).json()["status"] == "pushed"
    again = api.post(f"/api/v1/sales/companies/{cid}/approve", headers=h(f))
    assert again.json()["status"] == "approved"

    # A record Operaplex refuses is never marked sent: it goes back to researched
    # with the reason, and the push says so.
    async def refusing_bulk(records: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "inserted": 0,
            "skipped": 1,
            "duplicates": 0,
            "duplicateNames": [],
            "errors": [{"name": None, "error": "imperiumResearch too long"}],
        }

    monkeypatch.setattr(crm, "insert_each", refusing_bulk)
    msg = api.post("/api/v1/sales/push", headers=h(f)).json()["message"]
    assert "refused by Operaplex" in msg and "imperiumResearch too long" in msg
    c = api.get(f"/api/v1/sales/companies/{cid}", headers=h(f)).json()
    assert c["status"] == "researched" and c["crm_note"].startswith("NOT added")
    assert api.post(f"/api/v1/sales/companies/{cid}/approve", headers=h(f)).status_code == 200


def test_crm_error_names() -> None:
    batch = [{"name": "A Ltd"}, {"name": "B Ltd"}]
    assert crm._error({"index": 1, "message": "bad"}, batch) == {"name": "B Ltd", "error": "bad"}
    assert crm._error({"name": "A Ltd", "error": "x"}, batch)["name"] == "A Ltd"
    assert crm._error("oops", batch) == {"name": None, "error": "oops"}


def test_insert_each(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    sent: list[tuple[str, dict[str, Any]]] = []

    async def fake_post(c: Any, path: str, body: dict[str, Any]) -> httpx.Response:
        sent.append((path, body))
        if body["name"] == "Bad Ltd":
            return httpx.Response(400, json={"error": "name required"})
        return httpx.Response(201, json={"ok": True, "id": 7, "researchAdded": 1})

    monkeypatch.setattr(crm, "_post", fake_post)
    res = asyncio.run(
        crm.insert_each(
            [{"name": "Godrej Nigeria Ltd", "imperiumResearch": "text"}, {"name": "Bad Ltd"}]
        )
    )
    assert [p for p, _ in sent] == ["/api/dbrecords", "/api/dbrecords"]
    assert res["inserted"] == 1 and res["researchAdded"] == 1
    assert res["errors"] == [{"name": "Bad Ltd", "error": "400: name required"}]
