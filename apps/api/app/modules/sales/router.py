"""Sales Intelligence screens: the prospect register with its evidence,
candidates, the do-not-contact list, settings and the CRM link."""

import csv
import io
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import db
from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.security import CurrentUser, Founder, SignedIn
from app.modules.sales import crm, engine
from app.modules.sales.models import INDUSTRIES, domain_of, name_key

router = APIRouter(prefix="/sales", tags=["sales"])


class Company(BaseModel):
    id: UUID
    name: str
    website: str | None
    domain: str | None
    industry: str | None
    location: str | None
    status: str
    source: str
    priority: str | None
    fit: int | None
    intent: int | None
    combined: int | None
    products: list[str]
    flags: list[str]
    last_researched_at: datetime | None
    pushed_at: datetime | None
    created_at: datetime


class CompanyDetail(Company):
    profile: str | None
    industry_fit: str | None
    scale_band: str | None
    sites_band: str | None
    unverified_notes: str | None
    requirements: list[dict[str, Any]]
    next_action: str | None
    score_detail: dict[str, Any] | None
    reject_reason: str | None
    crm_note: str | None
    discovery_url: str | None
    duplicate_of_name: str | None
    evidence: list[dict[str, Any]]
    contacts: list[dict[str, Any]]
    runs: list[dict[str, Any]]


class Summary(BaseModel):
    summary: dict[str, Any]
    settings: dict[str, Any]
    month_spent_usd: float
    month_cap_usd: float
    crm_configured: bool
    industries: list[str]


class NewCompany(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    website: str | None = Field(default=None, max_length=300)
    industry: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=200)


class Added(BaseModel):
    id: UUID | None
    result: str


class Dnc(BaseModel):
    label: str = Field(min_length=2, max_length=200)
    website: str | None = Field(default=None, max_length=300)
    reason: str | None = Field(default=None, max_length=500)


class SettingsBody(BaseModel):
    enabled: bool | None = None
    push_enabled: bool | None = None
    research_per_day: int | None = Field(default=None, ge=0, le=30)
    monthly_cap_usd: float | None = Field(default=None, ge=0, le=100)
    mode: Literal["batch", "live"] | None = None
    validator_name: str | None = Field(default=None, max_length=100)
    owner_name: str | None = Field(default=None, max_length=100)


class DiscoverBody(BaseModel):
    industry: str | None = None
    count: int = Field(default=10, ge=1, le=25)


class PoolImport(BaseModel):
    csv: str = Field(min_length=3, max_length=2_000_000)


_COLS = """id, name, website, domain, industry, location, status, source, priority, fit, intent,
           combined, products, flags, last_researched_at, pushed_at, created_at"""

_SETTING_KEYS = {
    "enabled": "sales_intel_enabled",
    "push_enabled": "sales_push_enabled",
    "research_per_day": "sales_research_per_day",
    "monthly_cap_usd": "sales_intel_monthly_cap_usd",
    "mode": "sales_research_mode",
    "validator_name": "sales_validator_name",
    "owner_name": "sales_owner_name",
}


async def _settings(conn: Any) -> dict[str, Any]:
    rows = await conn.fetch(
        "select key, value from core.settings where key = any($1)", list(_SETTING_KEYS.values())
    )
    by_key = {r["key"]: r["value"] for r in rows}
    return {k: by_key.get(v) for k, v in _SETTING_KEYS.items()}


def _is_validator(user: CurrentUser, validator: str) -> bool:
    first = user.full_name.split()[0].lower() if user.full_name else ""
    return user.is_founder or validator.lower() in (user.full_name.lower(), first)


@router.get("/summary", response_model=Summary)
async def get_summary(_: SignedIn) -> Summary:
    async with db.connection() as conn:
        s = await engine.summary(conn)
        st = await _settings(conn)
        cap = float(st["monthly_cap_usd"] or 35)
    left = await gateway.sub_cap_left_usd("sales.research")
    return Summary(
        summary=s,
        settings=st,
        month_spent_usd=round(cap - (left if left is not None else cap), 2),
        month_cap_usd=cap,
        crm_configured=crm.configured(),
        industries=list(INDUSTRIES),
    )


@router.get("/companies", response_model=list[Company])
async def list_companies(
    _: SignedIn,
    status: str | None = Query(default=None, max_length=40),
    priority: str | None = Query(default=None, pattern="^[ABCD]$"),
    q: str | None = Query(default=None, max_length=100),
) -> list[Company]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            f"""select {_COLS} from sales.companies
                 where ($1::text is null or status = $1)
                   and ($2::text is null or priority = $2)
                   and ($3::text is null or name ilike '%' || $3 || '%')
                 order by combined desc nulls last, created_at desc limit 500""",
            status,
            priority,
            q,
        )
    return [Company(**dict(r)) for r in rows]


@router.get("/companies/{company_id}", response_model=CompanyDetail)
async def get_company(company_id: UUID, _: SignedIn) -> CompanyDetail:
    async with db.connection() as conn:
        c = await conn.fetchrow(
            """select c.*, d.name as duplicate_of_name from sales.companies c
                 left join sales.companies d on d.id = c.duplicate_of where c.id = $1""",
            company_id,
        )
        if c is None:
            raise ApiError(404, "not_found", "No such company")
        ev = await conn.fetch(
            """select kind, signal_type, claim, url, source_title, published_on, accessed_on, label
                 from sales.evidence where company_id = $1
                order by (signal_type is null), published_on desc nulls last""",
            company_id,
        )
        ct = await conn.fetch(
            """select name, title, channel, value, source_url, verification
                 from sales.contacts where company_id = $1 order by (name is null), name""",
            company_id,
        )
        runs = await conn.fetch(
            """select mode, status, searches, cost_usd_micros, error, created_at, finished_at
                 from sales.research_runs where company_id = $1 order by created_at desc
                limit 10""",
            company_id,
        )
    d = dict(c)
    return CompanyDetail(
        **{k: d[k] for k in CompanyDetail.model_fields if k in d},
        evidence=[dict(e) for e in ev],
        contacts=[dict(x) for x in ct],
        runs=[
            {**dict(r), "cost_usd": r["cost_usd_micros"] / 1_000_000, "cost_usd_micros": None}
            for r in runs
        ],
    )


@router.post("/companies", response_model=Added, status_code=201)
async def add(body: NewCompany, user: SignedIn, request: Request) -> Added:
    async with db.transaction() as conn:
        new_id, why = await engine.add_company(
            conn, body.name, body.website, body.industry, body.location, added_by=user.id
        )
        if why != "added":
            raise ApiError(409, "duplicate", f"Not added: {why}")
        await write_audit(
            conn,
            user.actor(request),
            "sales.company_added",
            "sales_company",
            new_id,
            after=body.model_dump(),
        )
    return Added(id=new_id, result=why)


@router.post("/companies/{company_id}/research", status_code=202)
async def research_now(
    company_id: UUID, user: Founder, request: Request, tasks: BackgroundTasks
) -> dict[str, str]:
    async with db.transaction() as conn:
        c = await conn.fetchrow("select status from sales.companies where id = $1", company_id)
        if c is None:
            raise ApiError(404, "not_found", "No such company")
        if c["status"] in ("researching", "queued"):
            raise ApiError(409, "busy", "Research is already running for this company")
        if c["status"] == "do_not_contact":
            raise ApiError(409, "dnc", "This company is on the do-not-contact list")
        await write_audit(
            conn, user.actor(request), "sales.research_now", "sales_company", company_id
        )
    if not gateway.live():
        raise ApiError(409, "ai_off", "AI calls are off (no key set)")
    tasks.add_task(engine.research_live, company_id)
    return {"status": "started"}


@router.post("/discover", status_code=202)
async def discover_now(
    body: DiscoverBody, user: Founder, request: Request, tasks: BackgroundTasks
) -> dict[str, str]:
    if body.industry and body.industry not in INDUSTRIES:
        raise ApiError(422, "industry", "Unknown industry")
    if not gateway.live():
        raise ApiError(409, "ai_off", "AI calls are off (no key set)")
    async with db.transaction() as conn:
        await write_audit(
            conn, user.actor(request), "sales.discover_now", "sales", None, after=body.model_dump()
        )
    tasks.add_task(engine.discover, body.industry, body.count)
    return {"status": "started"}


@router.post("/companies/{company_id}/approve", response_model=Company)
async def approve_for_crm(company_id: UUID, user: Founder, request: Request) -> Company:
    """Bimad sends a researched company to the CRM whatever its priority."""
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            f"""update sales.companies set status = 'pending_approval'
                 where id = $1 and status in ('researched', 'rejected', 'pending_approval',
                                              'pushed', 'validated', 'in_crm')
                 returning {_COLS}""",
            company_id,
        )
        if r is None:
            raise ApiError(409, "state", "Only researched companies can be sent to the CRM")
        await conn.execute(
            """update ai.drafts set status = 'approved', decided_by = $2, decided_at = now()
                where status = 'draft' and capability_key = 'sales.prospect'
                  and record_id = $1""",
            company_id,
            user.id,
        )
        await engine.apply_approval(conn, {"company_id": str(company_id)})
        await write_audit(
            conn, user.actor(request), "sales.approved_manually", "sales_company", company_id
        )
        r = await conn.fetchrow(f"select {_COLS} from sales.companies where id = $1", company_id)
    return Company(**dict(r))


@router.post("/companies/{company_id}/validated", response_model=Company)
async def mark_validated(company_id: UUID, user: SignedIn, request: Request) -> Company:
    async with db.transaction() as conn:
        validator = str(await engine.setting(conn, "sales_validator_name", "Joy"))
        if not _is_validator(user, validator):
            raise ApiError(403, "forbidden", f"Only {validator} or Bimad can validate")
        r = await conn.fetchrow(
            f"""update sales.companies set status = 'validated', validated_at = now(),
                       validated_by = $2
                 where id = $1 and status = 'pushed' returning {_COLS}""",
            company_id,
            user.id,
        )
        if r is None:
            raise ApiError(409, "state", "Only records pushed to the CRM can be validated")
        await write_audit(conn, user.actor(request), "sales.validated", "sales_company", company_id)
    return Company(**dict(r))


@router.get("/do-not-contact")
async def dnc_list(_: SignedIn) -> list[dict[str, Any]]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select d.id, d.label, d.domain, d.reason, d.created_at, u.full_name as added_by
                 from sales.do_not_contact d left join core.users u on u.id = d.added_by
                order by d.created_at desc"""
        )
    return [dict(r) for r in rows]


@router.post("/do-not-contact", status_code=201)
async def dnc_add(body: Dnc, user: SignedIn, request: Request) -> dict[str, Any]:
    dom, key = domain_of(body.website), name_key(body.label)
    async with db.transaction() as conn:
        new_id = await conn.fetchval(
            """insert into sales.do_not_contact (domain, name_key, label, reason, added_by)
               values ($1, $2, $3, $4, $5) returning id""",
            dom,
            key,
            body.label.strip(),
            body.reason,
            user.id,
        )
        n = await conn.execute(
            """update sales.companies set status = 'do_not_contact'
                where status in ('candidate', 'queued', 'researched', 'pending_approval',
                                 'approved', 'failed')
                  and (($1::text is not null and domain = $1) or name_key = $2)""",
            dom,
            key,
        )
        await conn.execute(
            """update ai.drafts set status = 'expired' where status = 'draft'
                 and capability_key = 'sales.prospect'
                 and record_id in (select id from sales.companies
                                    where status = 'do_not_contact')"""
        )
        await write_audit(
            conn,
            user.actor(request),
            "sales.dnc_added",
            "sales_dnc",
            new_id,
            after=body.model_dump(),
        )
    return {"id": new_id, "companies_stopped": int(str(n).split()[-1])}


@router.delete("/do-not-contact/{dnc_id}", status_code=204)
async def dnc_remove(dnc_id: UUID, user: Founder, request: Request) -> None:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            "delete from sales.do_not_contact where id = $1 returning label", dnc_id
        )
        if r is None:
            raise ApiError(404, "not_found", "No such entry")
        await write_audit(
            conn,
            user.actor(request),
            "sales.dnc_removed",
            "sales_dnc",
            dnc_id,
            before={"label": r["label"]},
        )


@router.put("/settings")
async def put_settings(body: SettingsBody, user: Founder, request: Request) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True)
    if (
        "monthly_cap_usd" in changes
        and changes["monthly_cap_usd"] > get_settings().ai_monthly_cap_usd
    ):
        raise ApiError(422, "cap", "The sales cap cannot exceed the total AI cap")
    async with db.transaction() as conn:
        before = await _settings(conn)
        for k, v in changes.items():
            await conn.execute(
                """insert into core.settings (key, value) values ($1, $2)
                   on conflict (key) do update set value = excluded.value, changed_at = now()""",
                _SETTING_KEYS[k],
                v,
            )
        after = await _settings(conn)
        await write_audit(
            conn,
            user.actor(request),
            "sales.settings",
            "settings",
            None,
            before=before,
            after=after,
        )
    return after


@router.post("/crm-check")
async def crm_check(_: Founder) -> dict[str, Any]:
    if not crm.configured():
        return {"ok": False, "message": "Set OPERAPLEX_JOYV_PASSWORD on Render first"}
    try:
        await crm.check_login()
    except crm.CrmError as e:
        return {"ok": False, "message": str(e)}
    except Exception:  # noqa: BLE001
        return {"ok": False, "message": "Operaplex could not be reached"}
    return {"ok": True, "message": "Signed in to Operaplex as JoyV"}


@router.post("/push", status_code=202)
async def push_now(user: Founder, request: Request, tasks: BackgroundTasks) -> dict[str, str]:
    """Pushes approved companies now and says what Operaplex did with each one;
    overnight batch results are collected in the background."""
    async with db.transaction() as conn:
        await write_audit(conn, user.actor(request), "sales.push_now", "sales", None)
    tasks.add_task(engine.collect_batches)
    try:
        msg = await engine.push_approved()
    except crm.CrmError as e:
        msg = f"Push failed: {e}"
    except Exception:  # noqa: BLE001
        msg = "Push failed: Operaplex could not be reached"
    return {"status": "done", "message": msg[:1000]}


@router.post("/pool-import")
async def pool_import(body: PoolImport, user: SignedIn, request: Request) -> dict[str, int]:
    """Companies already in the CRM pool (CSV with a name column, optional
    website and email) so research never repeats them."""
    async with db.connection() as conn:
        validator = str(await engine.setting(conn, "sales_validator_name", "Joy"))
    if not _is_validator(user, validator):
        raise ApiError(403, "forbidden", f"Only {validator} or Bimad can import the pool")
    reader = csv.DictReader(io.StringIO(body.csv))
    cols = {c.lower().strip(): c for c in (reader.fieldnames or [])}
    if "name" not in cols:
        raise ApiError(422, "csv", "The CSV needs a 'name' column")
    added = known = 0
    async with db.transaction() as conn:
        for row in reader:
            name = (row.get(cols["name"]) or "").strip()
            if len(name) < 2:
                continue
            site = (row.get(cols.get("website", ""), "") or "").strip()
            email = (row.get(cols.get("email", ""), "") or "").strip()
            if not site and "@" in email:
                site = email.split("@", 1)[1]
            _, why = await engine.add_company(
                conn,
                name[:200],
                site or None,
                source="crm_pool",
                status="in_crm",
                added_by=user.id,
            )
            if why == "added":
                added += 1
            else:
                known += 1
        await write_audit(
            conn,
            user.actor(request),
            "sales.pool_import",
            "sales",
            None,
            after={"added": added, "known": known},
        )
    return {"added": added, "already_known": known}


@router.get("/export.csv", response_class=PlainTextResponse)
async def export_csv(_: Founder) -> PlainTextResponse:
    """Approved and pushed prospects in the pool's field layout (fallback import)."""
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select * from sales.companies where status in ('approved', 'pushed', 'validated')
                order by approved_at"""
        )
        out = io.StringIO()
        fields = [
            "name",
            "email",
            "phone",
            "industry",
            "contactPerson",
            "designation",
            "notes",
            "country",
            "tags",
        ]
        w = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            contacts = await conn.fetch(
                "select * from sales.contacts where company_id = $1", r["id"]
            )
            rec = engine.crm_record(r, contacts)
            rec["tags"] = ", ".join(rec["tags"])
            w.writerow(rec)
    return PlainTextResponse(
        out.getvalue(),
        media_type="text/csv",
        headers={"content-disposition": "attachment; filename=sales-prospects.csv"},
    )
