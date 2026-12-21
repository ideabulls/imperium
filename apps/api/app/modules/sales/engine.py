"""Sales Intelligence engine: candidates -> research -> evidence checks ->
scores -> Bimad's Queue -> Operaplex pool (as JoyV) -> Joy validates.

Nothing leaves Imperium before Bimad approves it. The model never sets a
score; it only gathers sourced evidence (see scoring.py)."""

import json
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from app.ai import gateway
from app.core import clock, db
from app.modules.sales import crm
from app.modules.sales.models import (
    INDUSTRIES,
    PRODUCTS,
    Discovery,
    Research,
    domain_of,
    name_key,
)
from app.modules.sales.scoring import check, score

log = structlog.get_logger()

# Rough cost per company used to stay inside the sub-cap before spending.
EST_USD = {"live": 0.45, "batch": 0.30}
REFRESH_DAYS = 60

SYSTEM_RESEARCH = f"""You are Afroshine Sales Intelligence, a B2B market researcher for Afroshine
Global Solutions Ltd, a Nigerian technology company. You research ONE company and return
sourced evidence about whether it could need Afroshine's products:
{", ".join(PRODUCTS)}.
Target industries: {", ".join(INDUSTRIES[:-1])}.

Rules you must follow:
- Use web search and web fetch on open public pages only: the company's own site, annual
  reports, stock exchange filings, regulators, public tender and procurement notices,
  reputable news. Never use LinkedIn or any page that needs a login, and never get round
  a paywall or access control.
- Every finding needs the exact URL of the page that supports it, and the page's
  publication date when the page shows one (YYYY-MM-DD, or YYYY-MM; "" if none).
- Label each finding: "fact" (the page states it), "assumption" (your inference) or
  "unverified" (one weak or unclear source). Never present an inference as a fact.
- A generic company profile is NOT a buying signal. Use kind "signal" with a signal_type
  only for dated events: an open tender or RFP (tender); a new plant, warehouse, branch,
  site or acquisition (expansion); IT, ERP, security, HR-system hiring or announcements,
  or a security incident (technology); a new regulation forcing identity, access or
  workforce controls (regulatory). Prefer the most recent signals.
- Contacts: only people named with their title on a public page (leadership page,
  annual report, press release), and only contact details printed on a page. Never
  build an email address from a name pattern; never guess. Give the source_url.
- Needs: link each likely need to one Afroshine product, with the URLs of the findings
  that support it; "strong" only when a finding states the need directly.
- scale_band: large (listed, or 500+ staff, or a national brand), medium (100-499),
  small (<100), unknown. sites_band: many (5+ sites or 1000+ staff), several (2-4),
  single, unknown. Base both on sourced findings of kind scale or sites.
- If you cannot confirm something, say so in unverified_notes instead of filling gaps.
- next_action: one concrete, modest step for Afroshine's sales lead (no commitments).
Keep claims short and factual."""

SYSTEM_DISCOVER = f"""You find Nigerian companies that could buy enterprise software and
security systems from Afroshine Global Solutions Ltd ({", ".join(PRODUCTS)}).
Use web search on open public pages only (company sites, stock exchange lists, industry
association member lists, regulator licensee lists, reputable news, public tenders).
Return real companies operating in Nigeria, each with its website if you found one and the
URL of the page where you found it. Prefer medium and large organisations with several sites
or a large workforce, and those with recent expansion news or tenders. Never invent a
company or a website. Skip any company listed as already known."""


async def setting(conn: asyncpg.Connection, key: str, default: Any) -> Any:
    v = await conn.fetchval("select value from core.settings where key = $1", key)
    return default if v is None else v


async def is_dnc(conn: asyncpg.Connection, domain: str | None, key: str) -> bool:
    return bool(
        await conn.fetchval(
            """select 1 from sales.do_not_contact
                where ($1::text is not null and domain = $1) or name_key = $2 limit 1""",
            domain,
            key,
        )
    )


async def find_duplicate(
    conn: asyncpg.Connection, domain: str | None, key: str, exclude: UUID | None = None
) -> asyncpg.Record | None:
    r: asyncpg.Record | None = await conn.fetchrow(
        """select id, name, status from sales.companies
            where status <> 'duplicate' and ($3::uuid is null or id <> $3)
              and (($1::text is not null and domain = $1) or name_key = $2)
            order by created_at limit 1""",
        domain,
        key,
        exclude,
    )
    return r


async def add_company(
    conn: asyncpg.Connection,
    name: str,
    website: str | None = None,
    industry: str | None = None,
    location: str | None = None,
    source: str = "manual",
    discovery_url: str | None = None,
    added_by: UUID | None = None,
    status: str = "candidate",
) -> tuple[UUID | None, str]:
    """Returns (new id, 'added') or (existing id or None, why it was not added)."""
    key, dom = name_key(name), domain_of(website)
    if status != "in_crm" and await is_dnc(conn, dom, key):
        return None, "on the do-not-contact list"
    dup = await find_duplicate(conn, dom, key)
    if dup:
        return dup["id"], f"already known as {dup['name']} ({dup['status'].replace('_', ' ')})"
    new_id: UUID = await conn.fetchval(
        """insert into sales.companies (name, name_key, domain, website, industry, location,
               source, discovery_url, added_by, status)
           values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) returning id""",
        name.strip(),
        key,
        dom,
        website.strip() if website else None,
        industry,
        location,
        source,
        discovery_url,
        added_by,
        status,
    )
    return new_id, "added"


def research_prompt(c: asyncpg.Record | dict[str, Any], today: date) -> str:
    parts = [f"Today is {today.isoformat()}.", f"Company: {c['name']}"]
    if c.get("website"):
        parts.append(f"Website: {c['website']}")
    if c.get("industry"):
        parts.append(f"Industry (as recorded, check it): {c['industry']}")
    if c.get("location"):
        parts.append(f"Location (as recorded): {c['location']}")
    parts.append("Research this company in Nigeria and return the evidence as specified.")
    return "\n".join(parts)


# Storing a result ------------------------------------------------------------


async def store_research(
    company_id: UUID, run_id: UUID, r: Research, cost: int, searches: int
) -> str:
    today = clock.now_wat().date()
    checked = check(r, today)
    async with db.transaction() as conn:
        c = await conn.fetchrow(
            "select * from sales.companies where id = $1 for update", company_id
        )
        if c is None:
            return "company gone"
        await conn.execute(
            """update sales.research_runs set status = 'done', finished_at = now(),
                      cost_usd_micros = cost_usd_micros + $2, searches = searches + $3,
                      paused_content = null
                where id = $1""",
            run_id,
            cost,
            searches,
        )
        await conn.execute("delete from sales.evidence where company_id = $1", company_id)
        await conn.execute("delete from sales.contacts where company_id = $1", company_id)
        for f in checked["findings"]:
            await conn.execute(
                """insert into sales.evidence (company_id, run_id, kind, signal_type, claim, url,
                       source_title, published_on, label)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
                company_id,
                run_id,
                f["kind"],
                f["signal_type"],
                f["claim"],
                f["url"],
                f["source_title"],
                f["published_on"],
                f["label"],
            )
        for k in checked["contacts"]:
            await conn.execute(
                """insert into sales.contacts (company_id, name, title, channel, value,
                       source_url, verification)
                   values ($1, $2, $3, $4, $5, $6, $7)""",
                company_id,
                k["name"],
                k["title"],
                k["channel"],
                k["value"],
                k["source_url"],
                k["verification"],
            )
        dom = c["domain"] or domain_of(r.website)
        dup = await find_duplicate(conn, dom, c["name_key"], exclude=company_id)
        fields = {
            "industry": r.industry,
            "industry_fit": r.industry_fit,
            "scale_band": r.scale_band,
            "sites_band": r.sites_band,
        }
        weights = await setting(conn, "sales_score_weights", None)
        s = score(
            fields, checked["findings"], checked["needs"], checked["contacts"], today, weights
        )
        flags = s["flags"] + checked["dropped"][:10]
        status = "researched"
        if dup:
            status = "duplicate"
        elif await is_dnc(conn, dom, c["name_key"]):
            status = "do_not_contact"
        elif s["priority"] in ("A", "B"):
            status = "pending_approval"
        await conn.execute(
            """update sales.companies set
                   website = coalesce(website, nullif($2, '')),
                   domain = case when $3::uuid is null then coalesce(domain, $4) else domain end,
                   industry = $5, industry_fit = $6, scale_band = $7, sites_band = $8,
                   location = coalesce(nullif($9, ''), location), profile = $10,
                   unverified_notes = nullif($11, ''), fit = $12, intent = $13, combined = $14,
                   priority = $15, score_detail = $16, requirements = $17, products = $18,
                   next_action = $19, flags = $20, status = $21, duplicate_of = $3,
                   research_count = research_count + 1, last_researched_at = now(),
                   reject_reason = null
                where id = $1""",
            company_id,
            r.website.strip(),
            dup["id"] if dup else None,
            dom,
            r.industry,
            r.industry_fit,
            r.scale_band,
            r.sites_band,
            r.location.strip(),
            r.profile.strip()[:3000],
            r.unverified_notes.strip()[:3000],
            s["fit"],
            s["intent"],
            s["combined"],
            s["priority"],
            {"detail": s["detail"]},
            checked["needs"],
            sorted({n["product"] for n in checked["needs"]}),
            r.next_action.strip()[:1000],
            flags,
            status,
        )
        if status == "pending_approval":
            await _draft(conn, company_id)
    return f"{c['name']}: {s['priority']} ({s['combined']})" + (" duplicate" if dup else "")


async def _draft(conn: asyncpg.Connection, company_id: UUID) -> None:
    c = await conn.fetchrow("select * from sales.companies where id = $1", company_id)
    await conn.execute(
        "delete from ai.drafts where status = 'draft' and capability_key = 'sales.prospect' "
        "and record_id = $1",
        company_id,
    )
    needs = "; ".join(f"{n['need']} → {n['product']}" for n in (c["requirements"] or [])[:4])
    text = (
        f"{c['name']} ({c['industry'] or 'industry unknown'}, {c['location'] or 'Nigeria'}). "
        f"Fit {c['fit']}, Intent {c['intent']}, combined {c['combined']}: "
        f"Priority {c['priority']}. "
        + (f"Needs: {needs}. " if needs else "")
        + (f"Next: {c['next_action']}" if c["next_action"] else "")
    )
    draft_id = await conn.fetchval(
        """insert into ai.drafts (capability_key, record_type, record_id, risk, review_window,
               title, body, rationale)
           values ('sales.prospect', 'sales_company', $1, 'low', 3, $2, $3, $4) returning id""",
        company_id,
        f"Prospect {c['priority']}: {c['name']}",
        {"company_id": str(company_id), "text": text, "priority": c["priority"]},
        "; ".join(c["flags"][:3]) or "Evidence-backed, scored by fixed rules",
    )
    await conn.execute(
        "update sales.companies set draft_id = $2 where id = $1", company_id, draft_id
    )


# Queue hooks -------------------------------------------------------------------


async def apply_approval(conn: asyncpg.Connection, body: dict[str, Any]) -> None:
    await conn.execute(
        """update sales.companies set status = 'approved', approved_at = now()
            where id = $1 and status = 'pending_approval'""",
        UUID(str(body["company_id"])),
    )
    now = clock.now_wat()
    await conn.execute(
        """insert into ops.jobs (kind, payload, idempotency_key) values ('sales.push', $1, $2)
           on conflict (idempotency_key) do nothing""",
        {"day": now.date().isoformat()},
        f"sales.push:{now.strftime('%Y-%m-%dT%H:%M')}",
    )


async def apply_rejection(conn: asyncpg.Connection, body: dict[str, Any], reason: str) -> None:
    await conn.execute(
        """update sales.companies set status = 'rejected', reject_reason = $2
            where id = $1 and status = 'pending_approval'""",
        UUID(str(body["company_id"])),
        reason,
    )


# Research runs -------------------------------------------------------------------


async def _start_run(conn: asyncpg.Connection, company_id: UUID, mode: str) -> UUID:
    await conn.execute(
        "update sales.companies set status = 'researching' where id = $1", company_id
    )
    rid: UUID = await conn.fetchval(
        """insert into sales.research_runs (company_id, mode, status)
           values ($1, $2, 'queued') returning id""",
        company_id,
        mode,
    )
    return rid


async def _fail(company_id: UUID, run_id: UUID | None, error: str, back: str) -> None:
    async with db.transaction() as conn:
        if run_id:
            await conn.execute(
                """update sales.research_runs set status = 'failed', error = $2,
                          finished_at = now() where id = $1""",
                run_id,
                error[:500],
            )
        await conn.execute("update sales.companies set status = $2 where id = $1", company_id, back)


async def research_live(company_id: UUID) -> str:
    async with db.transaction() as conn:
        c = await conn.fetchrow("select * from sales.companies where id = $1", company_id)
        if c is None:
            return "no such company"
        run_id = await _start_run(conn, company_id, "live")
    try:
        res = await gateway.research(
            "sales.research",
            SYSTEM_RESEARCH,
            research_prompt(dict(c), clock.now_wat().date()),
            Research,
        )
    except gateway.AIRefused as e:
        back = "candidate" if e.result != "failure" else "failed"
        await _fail(company_id, run_id, str(e), back)
        return f"{c['name']}: {e}"
    return await store_research(company_id, run_id, res.parsed, res.cost_usd_micros, res.searches)


async def _working(conn: asyncpg.Connection, d: date) -> bool:
    return bool(await conn.fetchval("select core.is_working_day($1)", d))


async def run_daily_research(day: date) -> str:
    async with db.transaction() as conn:
        if not await setting(conn, "sales_intel_enabled", False):
            return "sales intelligence is off"
        if not await _working(conn, day):
            return "not a working day"
        per_day = int(await setting(conn, "sales_research_per_day", 6))
        mode = str(await setting(conn, "sales_research_mode", "batch"))
    left = await gateway.sub_cap_left_usd("sales.research") or 0
    n = min(per_day, int(left / EST_USD.get(mode, 0.45)))
    if n <= 0:
        return "sales budget for this month is used up"
    today = clock.now_wat().date()
    async with db.transaction() as conn:
        paused = await conn.fetch(
            """select r.id, r.company_id, r.paused_content from sales.research_runs r
                where r.status = 'paused' order by r.created_at limit $1""",
            n,
        )
        rows = await conn.fetch(
            """select * from sales.companies
                where status = 'candidate'
                   or (status in ('researched', 'rejected')
                       and last_researched_at < now() - make_interval(days => $2))
                order by (status = 'candidate') desc, created_at
                limit $1 for update skip locked""",
            max(n - len(paused), 0),
            REFRESH_DAYS,
        )
        picked: list[tuple[UUID, UUID, list[dict[str, Any]]]] = []
        for p in paused:
            c = await conn.fetchrow("select * from sales.companies where id = $1", p["company_id"])
            msgs = [
                {"role": "user", "content": research_prompt(dict(c), today)},
                {"role": "assistant", "content": p["paused_content"]},
            ]
            picked.append((p["company_id"], p["id"], msgs))
        for c in rows:
            if await is_dnc(conn, c["domain"], c["name_key"]):
                await conn.execute(
                    "update sales.companies set status = 'do_not_contact' where id = $1", c["id"]
                )
                continue
            rid = await _start_run(conn, c["id"], mode)
            picked.append(
                (c["id"], rid, [{"role": "user", "content": research_prompt(dict(c), today)}])
            )
    if not picked:
        return "no candidates to research"
    if mode == "live":
        async with db.transaction() as conn:
            for cid, rid, _ in picked:
                await conn.execute(
                    """insert into ops.jobs (kind, payload, idempotency_key)
                       values ('sales.research_one', $1, $2)
                       on conflict (idempotency_key) do nothing""",
                    {"day": today.isoformat(), "company_id": str(cid), "run_id": str(rid)},
                    f"sales.research_one:{rid}",
                )
        return f"{len(picked)} companies queued for live research"
    try:
        provider_id = await gateway.batch_submit(
            "sales.research", SYSTEM_RESEARCH, Research, [(str(rid), m) for _, rid, m in picked]
        )
    except gateway.AIRefused as e:
        for cid, rid, _ in picked:
            await _fail(cid, rid, str(e), "candidate")
        return f"batch not submitted: {e}"
    async with db.transaction() as conn:
        bid = await conn.fetchval(
            "insert into sales.batches (provider_id, requests) values ($1, $2) returning id",
            provider_id,
            len(picked),
        )
        for _, rid, _ in picked:
            await conn.execute(
                "update sales.research_runs set status = 'submitted', batch_id = $2 where id = $1",
                rid,
                bid,
            )
    return f"{len(picked)} companies sent for overnight research"


async def research_one_job(payload: dict[str, Any]) -> str:
    """Live mode: one company per job (the run was created when it was queued)."""
    cid, rid = UUID(str(payload["company_id"])), UUID(str(payload["run_id"]))
    async with db.connection() as conn:
        c = await conn.fetchrow("select * from sales.companies where id = $1", cid)
    if c is None:
        return "no such company"
    try:
        res = await gateway.research(
            "sales.research",
            SYSTEM_RESEARCH,
            research_prompt(dict(c), clock.now_wat().date()),
            Research,
        )
    except gateway.AIRefused as e:
        await _fail(cid, rid, str(e), "candidate" if e.result != "failure" else "failed")
        return f"{c['name']}: {e}"
    return await store_research(cid, rid, res.parsed, res.cost_usd_micros, res.searches)


async def collect_batches() -> str:
    async with db.connection() as conn:
        batches = await conn.fetch("select * from sales.batches where status = 'submitted'")
    notes: list[str] = []
    for b in batches:
        try:
            results = await gateway.batch_collect("sales.research", b["provider_id"], Research)
        except Exception as e:  # noqa: BLE001 - try again on the next collect
            notes.append(f"batch {b['provider_id']}: {e}")
            continue
        if results is None:
            notes.append("batch still running")
            continue
        async with db.connection() as conn:
            runs = await conn.fetch(
                "select id, company_id from sales.research_runs where batch_id = $1", b["id"]
            )
        for run in runs:
            out = results.get(str(run["id"]), "missing from batch results")
            if isinstance(out, str):
                await _fail(run["company_id"], run["id"], out, "failed")
            elif out.paused_content is not None:
                async with db.transaction() as conn:
                    await conn.execute(
                        """update sales.research_runs set status = 'paused', paused_content = $2,
                                  cost_usd_micros = cost_usd_micros + $3,
                                  searches = searches + $4
                            where id = $1""",
                        run["id"],
                        json.loads(json.dumps(out.paused_content)),
                        out.cost_usd_micros,
                        out.searches,
                    )
            else:
                notes.append(
                    await store_research(
                        run["company_id"], run["id"], out.parsed, out.cost_usd_micros, out.searches
                    )
                )
        async with db.transaction() as conn:
            await conn.execute(
                "update sales.batches set status = 'ended', ended_at = now() where id = $1",
                b["id"],
            )
    return "; ".join(notes) or "nothing to collect"


# Discovery ---------------------------------------------------------------------


async def discover(industry: str | None = None, count: int | None = None) -> str:
    async with db.connection() as conn:
        industries = list(await setting(conn, "sales_industries", list(INDUSTRIES[:-1])))
        n = count or int(await setting(conn, "sales_discover_per_week", 15))
        known = await conn.fetch(
            "select name from sales.companies order by created_at desc limit 200"
        )
    if not industry:
        week = clock.now_wat().date().isocalendar().week
        industry = industries[week % len(industries)]
    prompt = (
        f"Find up to {n} companies in Nigeria in the {industry} industry "
        "that fit the brief.\nAlready known (skip these): "
        + (", ".join(r["name"] for r in known) or "none")
    )
    try:
        res = await gateway.research(
            "sales.discover", SYSTEM_DISCOVER, prompt, Discovery, max_searches=6, max_fetches=2
        )
    except gateway.AIRefused as e:
        return f"discovery not run: {e}"
    added = skipped = 0
    async with db.transaction() as conn:
        for cand in res.parsed.candidates[:n]:
            new_id, why = await add_company(
                conn,
                cand.name,
                cand.website or None,
                cand.industry if cand.industry != "Other" else industry,
                cand.location or None,
                source="discovery",
                discovery_url=cand.source_url or None,
            )
            if why == "added":
                added += 1
            else:
                skipped += 1
    return f"{industry}: {added} new candidates, {skipped} skipped"


async def weekly_discover(day: date) -> str:
    async with db.connection() as conn:
        if not await setting(conn, "sales_intel_enabled", False):
            return "sales intelligence is off"
    return await discover()


# CRM push ----------------------------------------------------------------------


def research_text(
    c: asyncpg.Record, contacts: list[asyncpg.Record], evidence: list[asyncpg.Record]
) -> str:
    """The full research for the CRM's Imperium Research column (plain text)."""
    today = clock.now_wat().date().isoformat()
    lines = [
        f"IMPERIUM SALES INTELLIGENCE: {c['name']}",
        f"Prepared {today}. Public web research; labels show fact, assumption or unverified.",
        "",
        f"Website: {c['website'] or '-'}",
        f"Industry: {c['industry'] or '-'} | Location: {c['location'] or '-'}",
        f"Priority {c['priority']} | Fit {c['fit']} | Intent {c['intent']} | "
        f"Combined {c['combined']} (Fit 60% + Intent 40%)",
        "",
        "PROFILE",
        c["profile"] or "-",
        "",
        "LIKELY NEEDS AND AFROSHINE PRODUCTS",
    ]
    lines += [
        f"- {n['need']} -> {n['product']} ({n['strength']})" for n in (c["requirements"] or [])
    ] or ["- none evidenced"]
    lines += ["", "DECISION-MAKERS AND CONTACTS"]
    lines += [
        "- "
        + ", ".join(x for x in (k["name"] or "Company channel", k["title"], k["value"]) if x)
        + f" [{k['verification']}]"
        + (f" source: {k['source_url']}" if k["source_url"] else "")
        for k in contacts
    ] or ["- no sourced contacts"]
    lines += ["", "EVIDENCE"]
    lines += [
        f"- [{e['label']}{'/' + e['signal_type'] if e['signal_type'] else ''}] {e['claim']} "
        f"(published {e['published_on'] or 'undated'}, read {e['accessed_on']}) {e['url']}"
        for e in evidence
    ] or ["- none"]
    detail = (c["score_detail"] or {}).get("detail", [])
    if detail:
        lines += ["", "HOW THE SCORE WAS BUILT"]
        lines += [
            f"- {d['score'].title()} / {d['factor']}: {d['points']}/{d['max']} ({d['why']})"
            for d in detail
        ]
    if c["flags"]:
        lines += ["", "FLAGS"] + [f"- {f}" for f in c["flags"]]
    if c["unverified_notes"]:
        lines += ["", "UNVERIFIED NOTES", c["unverified_notes"]]
    lines += ["", f"Recommended next action: {c['next_action'] or '-'}"]
    return "\n".join(lines)[:190_000]


def crm_record(
    c: asyncpg.Record,
    contacts: list[asyncpg.Record],
    evidence: list[asyncpg.Record] | None = None,
) -> dict[str, Any]:
    named = next((k for k in contacts if k["verification"] == "verified" and k["name"]), None)
    email = next(
        (
            k["value"]
            for k in contacts
            if k["channel"] == "email" and k["verification"] == "verified"
        ),
        "",
    )
    phone = next(
        (
            k["value"]
            for k in contacts
            if k["channel"] == "phone" and k["verification"] == "verified"
        ),
        "",
    )
    needs = "; ".join(f"{n['need']} ({n['product']})" for n in (c["requirements"] or []))
    notes = "\n".join(
        line
        for line in (
            "Source: Imperium Sales Intelligence (public web research). Validate before use.",
            f"Website: {c['website'] or '-'}",
            f"Location: {c['location'] or '-'}",
            f"Priority {c['priority']} · Fit {c['fit']} · Intent {c['intent']} · "
            f"Combined {c['combined']}",
            f"Products: {', '.join(c['products']) or '-'}",
            f"Needs: {needs or '-'}",
            f"Next action: {c['next_action'] or '-'}",
            f"Profile: {c['profile'] or '-'}",
            f"Evidence: Imperium > Sales > {c['name']} ({c['id']})",
        )
    )
    return {
        "name": c["name"],
        "email": email,
        "phone": phone,
        "industry": c["industry"] or "",
        "contactPerson": named["name"] if named else "",
        "designation": (named["title"] or "") if named else "",
        "notes": notes[:4000],
        "country": "Nigeria",
        "tags": ["sales-intelligence", f"priority-{str(c['priority']).lower()}", "to-validate"],
        "emailOptOut": False,
        # Plain text, the simplest form Operaplex accepts; the text carries its own
        # title and source lines.
        "imperiumResearch": (
            f"Sales Intelligence research ({clock.now_wat().date().isoformat()})\n"
            "Source: Imperium\n\n" + research_text(c, contacts, evidence or [])
        )[:200_000],
    }


async def _staff_by_name(conn: asyncpg.Connection, name: str) -> UUID | None:
    v: UUID | None = await conn.fetchval(
        """select id from core.users where status = 'active' and role <> 'founder'
             and (lower(full_name) = lower($1) or lower(split_part(full_name, ' ', 1)) = lower($1))
           order by created_at limit 1""",
        name,
    )
    return v


async def _working_days_ahead(conn: asyncpg.Connection, start: date, n: int) -> date:
    d, left = start, n
    while left > 0:
        d += timedelta(days=1)
        if await _working(conn, d):
            left -= 1
    return d


async def _task(
    conn: asyncpg.Connection,
    owner: UUID,
    title: str,
    description: str,
    due: date,
    by: UUID | None,
    draft_id: UUID | None = None,
) -> UUID:
    from app.modules.tasks.router import _ack_due, _event, _notify

    ack = await _ack_due(conn, owner)
    r = await conn.fetchrow(
        """insert into work.tasks (title, description, owner_id, priority, due_on,
               original_due_on, state, assigned_at, ack_due_at, created_by, source,
               source_draft_id)
           values ($1, $2, $3, 'normal', $4, $4, 'assigned', now(), $5, $6, 'ai', $7)
           returning id, number""",
        title[:200],
        description[:4000],
        owner,
        due,
        ack,
        by,
        draft_id,
    )
    await _event(conn, r["id"], by, "created", None, "assigned")
    await _notify(conn, owner, "task.assigned", r["id"], f"New task #{r['number']}: {title}")
    tid: UUID = r["id"]
    return tid


async def push_approved() -> str:
    async with db.connection() as conn:
        if not await setting(conn, "sales_push_enabled", False):
            return "CRM push is off"
        rows = await conn.fetch(
            "select * from sales.companies where status = 'approved' order by approved_at"
        )
    if not rows:
        return "nothing approved to push"
    if not crm.configured():
        return "JoyV password not set; approved prospects wait"
    ids = [r["id"] for r in rows]
    async with db.connection() as conn:
        records = []
        keep = []
        for r in rows:
            if await is_dnc(conn, r["domain"], r["name_key"]):
                continue
            contacts = await conn.fetch(
                "select * from sales.contacts where company_id = $1", r["id"]
            )
            evidence = await conn.fetch(
                """select * from sales.evidence where company_id = $1
                    order by (signal_type is null), published_on desc nulls last""",
                r["id"],
            )
            records.append(crm_record(r, contacts, evidence))
            keep.append(r)
    try:
        res = await crm.insert_each(records)
    except (crm.CrmError, Exception) as e:  # noqa: BLE001
        async with db.transaction() as conn:
            await conn.execute(
                """insert into sales.crm_pushes (company_ids, status, error)
                   values ($1, 'failed', $2)""",
                ids,
                str(e)[:500],
            )
            founder = await conn.fetchval(
                "select id from core.users where role = 'founder' and status = 'active' limit 1"
            )
            hour = clock.now_wat().hour
            if founder and hour >= 17:
                await conn.execute(
                    """insert into core.notifications (recipient_id, kind, record_type, title)
                       values ($1, 'sales.push_failed', 'sales', $2)""",
                    founder,
                    f"Could not push {len(records)} approved prospects to the CRM: {e}",
                )
        raise
    dupes = {str(n).lower() for n in res.get("duplicateNames") or []}
    errors: list[dict[str, Any]] = list(res.get("errors") or [])
    refused = {str(e["name"]).lower(): e["error"] for e in errors if e.get("name")}
    unnamed = [e["error"] for e in errors if not e.get("name")]
    rest = [r for r in keep if r["name"].lower() not in dupes | refused.keys()]
    if unnamed and int(res["inserted"]) < len(rest):
        # Operaplex refused some records without naming them: treat every record it did
        # not clearly accept as refused, so nothing is marked sent that never arrived.
        # A record that did arrive comes back as a duplicate on the next push.
        for r in rest:
            refused[r["name"].lower()] = "; ".join(unnamed)
    today = clock.now_wat().date()
    async with db.transaction() as conn:
        founder = await conn.fetchval(
            "select id from core.users where role = 'founder' and status = 'active' limit 1"
        )
        validator = await _staff_by_name(
            conn, str(await setting(conn, "sales_validator_name", "Joy"))
        )
        owner = await _staff_by_name(conn, str(await setting(conn, "sales_owner_name", "Abdul")))
        pushed = [r for r in keep if r["name"].lower() not in dupes | refused.keys()]
        for r in keep:
            why = refused.get(r["name"].lower())
            if why is not None:
                # Back to researched so Bimad can fix it and approve again.
                await conn.execute(
                    """update sales.companies set status = 'researched', crm_note = $2
                        where id = $1""",
                    r["id"],
                    f"NOT added: Operaplex refused it ({why})"[:500],
                )
                continue
            dup = r["name"].lower() in dupes
            await conn.execute(
                """update sales.companies set status = $2, pushed_at = now(), crm_note = $3
                    where id = $1""",
                r["id"],
                "in_crm" if dup else "pushed",
                "already in the CRM pool (skipped by Operaplex)" if dup else "added as JoyV",
            )
        task_id = None
        if pushed and validator:
            names = "\n".join(f"- {r['name']} (Priority {r['priority']})" for r in pushed)
            task_id = await _task(
                conn,
                validator,
                f"Validate {len(pushed)} Sales Intelligence record(s) in the CRM pool",
                "Imperium added these to the Operaplex Database Pool as JoyV, tagged "
                "to-validate. Check each against its evidence in Imperium > Sales, fix or "
                "delete in the CRM, remove the to-validate tag, then mark it validated in "
                f"Imperium.\n{names}",
                await _working_days_ahead(conn, today, 1),
                founder,
            )
        if owner:
            for r in pushed:
                days = 2 if r["priority"] == "A" else 10
                await _task(
                    conn,
                    owner,
                    f"Review prospect and plan outreach: {r['name']}",
                    f"Priority {r['priority']} (Fit {r['fit']}, Intent {r['intent']}). "
                    f"Suggested next step: {r['next_action'] or '-'}. "
                    "Evidence and contacts: Imperium > Sales. No commitments without Bimad.",
                    await _working_days_ahead(conn, today, days),
                    founder,
                    await conn.fetchval(
                        """select id from ai.drafts where capability_key = 'sales.prospect'
                              and record_id = $1 and status in ('approved', 'edited_approved')
                            order by decided_at desc limit 1""",
                        r["id"],
                    ),
                )
        await conn.execute(
            """insert into sales.crm_pushes (company_ids, status, inserted, duplicates, result,
                   task_id)
               values ($1, 'ok', $2, $3, $4, $5)""",
            [r["id"] for r in keep],
            int(res["inserted"]),
            int(res["duplicates"]),
            res,
            task_id,
        )
    msg = (
        f"Added {res['inserted']} to the CRM pool, with research attached to "
        f"{res.get('researchAdded', 0)}"
    )
    if dupes:
        msg += f"; skipped as already in the pool: {', '.join(sorted(dupes))}"
    if refused:
        msg += "; refused by Operaplex: " + "; ".join(f"{n} ({w})" for n, w in refused.items())
    return msg


async def collect_and_push(day: date | None = None) -> str:
    first = await collect_batches()
    try:
        second = await push_approved()
    except Exception as e:  # noqa: BLE001 - recorded in crm_pushes; retried next run
        second = f"push failed: {e}"
    return f"{first}; {second}"


async def push_job(_: dict[str, Any]) -> str:
    return await push_approved()


# Summary for the brief -----------------------------------------------------------


async def summary(conn: asyncpg.Connection) -> dict[str, Any]:
    rows = await conn.fetch(
        "select status, priority, count(*) as n from sales.companies group by 1, 2"
    )
    by_status: dict[str, int] = {}
    by_priority: dict[str, int] = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + r["n"]
        if r["priority"]:
            by_priority[r["priority"]] = by_priority.get(r["priority"], 0) + r["n"]
    week = await conn.fetchrow(
        """select count(*) filter (where last_researched_at > now() - interval '7 days')
                    as researched,
                  count(*) filter (where pushed_at > now() - interval '7 days') as pushed
             from sales.companies"""
    )
    return {
        "enabled": bool(await setting(conn, "sales_intel_enabled", False)),
        "waiting_approval": by_status.get("pending_approval", 0),
        "approved_not_pushed": by_status.get("approved", 0),
        "to_validate": by_status.get("pushed", 0),
        "researched_7d": week["researched"],
        "pushed_7d": week["pushed"],
        "by_status": by_status,
        "by_priority": by_priority,
    }
