"""Starting-data import sheets (Sprint 9). Queen and Joy fill CSV sheets (Excel or
Google Sheets, saved as CSV); the API checks every row first (dry run), and loads
only when the whole sheet is clean. People and areas are matched by name."""

import csv
import io
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser, SignedIn

router = APIRouter(prefix="/imports", tags=["golive"])

Kind = Literal["tasks", "objectives", "knowledge", "holidays", "leave"]

TEMPLATES: dict[str, tuple[list[str], list[str]]] = {
    "tasks": (
        [
            "title",
            "owner",
            "area",
            "due_on",
            "priority",
            "size",
            "done_means",
            "details",
            "objective",
        ],
        [
            "Send Lagos State proposal",
            "Abdul",
            "Sales",
            "2027-03-12",
            "high",
            "medium",
            "Proposal PDF sent",
            "",
            "Win 3 government clients",
        ],
    ),
    "objectives": (
        ["quarter", "objective", "owner", "key_result", "start", "target", "now", "unit"],
        [
            "2027-Q1",
            "Win 3 government clients",
            "Abdul",
            "Signed contracts",
            "0",
            "3",
            "0",
            "deals",
        ],
    ),
    "knowledge": (
        ["kind", "title", "body", "what_happened", "do_next_time", "tags", "area", "review_on"],
        [
            "procedure",
            "Invoice approval steps",
            "Queen checks, Bimad signs, then send.",
            "",
            "",
            "finance;invoices",
            "Finance",
            "",
        ],
    ),
    "holidays": (["date", "name"], ["2027-04-02", "Good Friday"]),
    "leave": (
        ["person", "kind", "starts_on", "ends_on", "note"],
        ["Queen", "annual", "2027-04-06", "2027-04-09", "Family visit"],
    ),
}
WHO: dict[str, str] = {
    "tasks": "founder",
    "objectives": "founder",
    "knowledge": "curator",
    "holidays": "coordinator",
    "leave": "coordinator",
}


class ImportBody(BaseModel):
    kind: Kind
    csv: str = Field(min_length=1, max_length=1_000_000)
    commit: bool = False


class RowError(BaseModel):
    row: int
    message: str


class ImportResult(BaseModel):
    kind: str
    rows: int
    errors: list[RowError]
    loaded: int
    preview: list[dict[str, Any]]


def _allowed(user: CurrentUser, kind: str) -> bool:
    who = WHO[kind]
    if user.is_founder:
        return True
    if who == "curator":
        return user.is_knowledge_curator
    if who == "coordinator":
        return user.is_coordinator
    return False


@router.get("/templates/{kind}", response_class=PlainTextResponse)
async def template(kind: Kind, _: SignedIn) -> str:
    head, example = TEMPLATES[kind]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(head)
    w.writerow(example)
    return out.getvalue()


class Lookup:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self.conn = conn
        self.people: dict[str, UUID] = {}
        self.hats: dict[str, UUID] = {}
        self.objectives: dict[str, UUID] = {}

    async def load(self) -> None:
        for r in await self.conn.fetch(
            "select id, full_name from core.users where status <> 'deactivated'"
        ):
            self.people[r["full_name"].lower()] = r["id"]
            self.people.setdefault(r["full_name"].split()[0].lower(), r["id"])
        for r in await self.conn.fetch(
            "select id, key, name from core.hats where status = 'active'"
        ):
            self.hats[r["name"].lower()] = r["id"]
            self.hats.setdefault(r["key"].lower(), r["id"])
            self.hats.setdefault(r["name"].split()[0].lower(), r["id"])
        for r in await self.conn.fetch(
            "select id, title from work.objectives where status = 'active'"
        ):
            self.objectives[r["title"].lower()] = r["id"]

    def person(self, v: str) -> UUID | None:
        if not v:
            return None
        u = self.people.get(v.strip().lower())
        if u is None:
            raise ValueError(f"no person called '{v}'")
        return u

    def hat(self, v: str) -> UUID | None:
        if not v:
            return None
        h = self.hats.get(v.strip().lower())
        if h is None:
            raise ValueError(f"no area called '{v}'")
        return h

    def objective(self, v: str) -> UUID | None:
        if not v:
            return None
        o = self.objectives.get(v.strip().lower())
        if o is None:
            raise ValueError(f"no active objective called '{v}'")
        return o


def _date(v: str, field: str, required: bool = False) -> date | None:
    v = v.strip()
    if not v:
        if required:
            raise ValueError(f"{field} is required")
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            from datetime import datetime

            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{field} '{v}' is not a date (use 2027-03-12 or 12/03/2027)")


def _num(v: str, field: str) -> float | None:
    v = v.strip().replace(",", "")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        raise ValueError(f"{field} '{v}' is not a number") from None


def _need(v: str, field: str, lo: int = 3) -> str:
    v = v.strip()
    if len(v) < lo:
        raise ValueError(f"{field} is required")
    return v


def _choice(v: str, field: str, options: tuple[str, ...], default: str | None) -> str | None:
    v = v.strip().lower().replace(" ", "_")
    if not v:
        return default
    if v not in options:
        raise ValueError(f"{field} must be one of: {', '.join(options)}")
    return v


Parsed = dict[str, Any]
Writer = Callable[[asyncpg.Connection, Parsed, UUID], Awaitable[None]]


def parse_row(kind: str, r: dict[str, str], lk: Lookup) -> Parsed:
    def g(k: str) -> str:
        return (r.get(k) or "").strip()

    if kind == "tasks":
        return {
            "title": _need(g("title"), "title"),
            "owner_id": lk.person(g("owner")),
            "hat_id": lk.hat(g("area")),
            "due_on": _date(g("due_on"), "due_on"),
            "priority": _choice(
                g("priority"), "priority", ("low", "normal", "high", "urgent"), "normal"
            ),
            "effort_size": _choice(g("size"), "size", ("small", "medium", "large"), None),
            "definition_of_done": g("done_means") or None,
            "description": g("details") or None,
            "objective_id": lk.objective(g("objective")),
        }
    if kind == "objectives":
        q = g("quarter").upper()
        if not (len(q) == 7 and q[4:6] == "-Q" and q[6] in "1234" and q[:4].isdigit()):
            raise ValueError("quarter must look like 2027-Q1")
        return {
            "quarter": q,
            "objective": _need(g("objective"), "objective"),
            "owner_id": lk.person(g("owner")),
            "key_result": g("key_result") or None,
            "start": _num(g("start"), "start") or 0.0,
            "target": _num(g("target"), "target"),
            "now": _num(g("now"), "now"),
            "unit": g("unit") or None,
        }
    if kind == "knowledge":
        return {
            "kind": _choice(
                g("kind"),
                "kind",
                ("fact", "procedure", "policy", "lesson", "contact", "faq"),
                "fact",
            ),
            "title": _need(g("title"), "title"),
            "body": _need(g("body"), "body"),
            "what_happened": g("what_happened") or None,
            "do_next_time": g("do_next_time") or None,
            "tags": sorted(
                {t.strip().lower() for t in g("tags").replace(",", ";").split(";") if t.strip()}
            ),
            "hat_id": lk.hat(g("area")),
            "review_on": _date(g("review_on"), "review_on"),
        }
    if kind == "holidays":
        return {"day": _date(g("date"), "date", True), "name": _need(g("name"), "name", 2)}
    # leave
    start = _date(g("starts_on"), "starts_on", True)
    end = _date(g("ends_on"), "ends_on") or start
    if start and end and end < start:
        raise ValueError("ends_on is before starts_on")
    uid = lk.person(g("person"))
    if uid is None:
        raise ValueError("person is required")
    return {
        "user_id": uid,
        "kind": _choice(
            g("kind"), "kind", ("annual", "casual", "sick", "travel", "field_day"), "annual"
        ),
        "starts_on": start,
        "ends_on": end,
        "note": g("note") or None,
    }


async def write_row(
    conn: asyncpg.Connection, kind: str, p: Parsed, by: UUID, curator: bool
) -> None:
    if kind == "tasks":
        state = "assigned" if p["owner_id"] else "approved"
        await conn.execute(
            """insert into work.tasks (title, description, definition_of_done, owner_id, hat_id,
                   priority, effort_size, due_on, original_due_on, state, assigned_at, ack_due_at,
                   source, objective_id, created_by)
               values ($1, $2, $3, $4, $5, $6::work.task_priority, $7::work.effort_size, $8, $8,
                       $9::work.task_state,
                       case when $4::uuid is null then null else now() end,
                       case when $4::uuid is null then null
                            else core.add_working_hours(now(), 2, $4) end,
                       'import', $10, $11)""",
            p["title"],
            p["description"],
            p["definition_of_done"],
            p["owner_id"],
            p["hat_id"],
            p["priority"],
            p["effort_size"],
            p["due_on"],
            state,
            p["objective_id"],
            by,
        )
        if p["owner_id"]:
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title)
                   values ($1, 'task.assigned', 'task', $2)""",
                p["owner_id"],
                f"New task: {p['title']}",
            )
    elif kind == "objectives":
        oid = await conn.fetchval(
            "select id from work.objectives where quarter = $1 and lower(title) = lower($2)",
            p["quarter"],
            p["objective"],
        )
        if oid is None:
            oid = await conn.fetchval(
                """insert into work.objectives (quarter, title, owner_id, sort_order, created_by)
                   values ($1, $2, $3, (select count(*) from work.objectives
                                        where quarter = $1) + 1, $4) returning id""",
                p["quarter"],
                p["objective"],
                p["owner_id"],
                by,
            )
        if p["key_result"]:
            await conn.execute(
                """insert into work.key_results (objective_id, title, start_value, target_value,
                       current_value, unit, sort_order, updated_by)
                   values ($1, $2, $3::numeric, $4::numeric, coalesce($5::numeric, $3::numeric), $6,
                           (select count(*) from work.key_results where objective_id = $1), $7)""",
                oid,
                p["key_result"],
                p["start"],
                p["target"],
                p["now"],
                p["unit"],
                by,
            )
    elif kind == "knowledge":
        # loaded by the curator as 'submitted'; Bimad approves (batch) as usual
        await conn.execute(
            """insert into knowledge.units (kind, title, body, what_happened, do_next_time, tags,
                   hat_id, review_on, status, proposed_by, curated_by, curated_at)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)""",
            p["kind"],
            p["title"],
            p["body"],
            p["what_happened"],
            p["do_next_time"],
            p["tags"],
            p["hat_id"],
            p["review_on"],
            "submitted" if curator else "draft",
            by,
            by if curator else None,
            clock.now_wat() if curator else None,
        )
    elif kind == "holidays":
        await conn.execute(
            """insert into core.holidays (day, name, created_by) values ($1, $2, $3)
               on conflict (day) do update set name = excluded.name""",
            p["day"],
            p["name"],
            by,
        )
    else:
        await conn.execute(
            """insert into core.leave_entries (user_id, kind, starts_on, ends_on, note,
                   created_by)
               values ($1, $2::core.leave_kind, $3, $4, $5, $6)""",
            p["user_id"],
            p["kind"],
            p["starts_on"],
            p["ends_on"],
            p["note"],
            by,
        )


@router.post("", response_model=ImportResult)
async def run_import(body: ImportBody, user: SignedIn, request: Request) -> ImportResult:
    if not _allowed(user, body.kind):
        raise ApiError(403, "forbidden", "You can't import this sheet")
    text = body.csv.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    head = [h.strip().lower() for h in (reader.fieldnames or [])]
    reader.fieldnames = head
    need = TEMPLATES[body.kind][0]
    missing = [c for c in need if c not in head]
    if missing:
        raise ApiError(
            422,
            "columns",
            f"Missing columns: {', '.join(missing)}. Download the template to see the layout.",
        )
    rows = [r for r in reader if any((v or "").strip() for v in r.values() if isinstance(v, str))]
    if len(rows) > 1000:
        raise ApiError(422, "too_many", "At most 1,000 rows per sheet")
    errors: list[RowError] = []
    parsed: list[Parsed] = []
    async with db.transaction() as conn:
        lk = Lookup(conn)
        await lk.load()
        for i, r in enumerate(rows, start=2):
            try:
                parsed.append(parse_row(body.kind, r, lk))
            except ValueError as e:
                errors.append(RowError(row=i, message=str(e)))
        loaded = 0
        if body.commit and not errors:
            curator = user.is_founder or user.is_knowledge_curator
            for p in parsed:
                await write_row(conn, body.kind, p, user.id, curator)
                loaded += 1
            await write_audit(
                conn,
                user.actor(request),
                f"import.{body.kind}",
                "import",
                None,
                after={"rows": loaded},
            )
    preview = [{k: (str(v) if v is not None else None) for k, v in p.items()} for p in parsed[:10]]
    return ImportResult(
        kind=body.kind, rows=len(rows), errors=errors, loaded=loaded, preview=preview
    )
