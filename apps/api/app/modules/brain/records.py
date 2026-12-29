"""Founder records: what Bimad tells Imperium directly, in seven sections on the
Knowledge tab, typed in one at a time or uploaded as JSON.

Only Bimad sees and adds them, plus the people Bimad gives access in Settings.
Sensitive information needs a second permission. Someone with access changes only
what they added themselves; Bimad changes everything and alone answers questions.

A record informs Imperium and creates nothing: no objective, task or decision.
Imperium uses records for Bimad's own questions, the strategy reviews and the
Strategic Intelligence Note. Sensitive ones serve only Bimad's own questions."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from pydantic_core import PydanticSerializationError

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser, Founder, SignedIn
from app.modules.brain.common import founder_id, notify
from app.modules.brain.knowledge import query_words

router = APIRouter(prefix="/records", tags=["brain"])

Section = Literal[
    "confirmed_facts",
    "business_objectives",
    "employee_responsibilities",
    "business_opportunities",
    "strategic_recommendations",
    "open_questions",
    "sensitive_information",
]
SECTIONS: tuple[Section, ...] = get_args(Section)
SENSITIVE: Section = "sensitive_information"
QUESTIONS: Section = "open_questions"

# The extra fields of each section and what else a file may call them.
FIELDS: dict[str, dict[str, tuple[str, ...]]] = {
    "business_objectives": {
        "target": ("goal",),
        "due": ("deadline", "due_date", "due_on", "by_when", "timeline"),
    },
    "employee_responsibilities": {
        "person": ("employee", "employee_name", "staff", "full_name"),
        "role": ("job_title", "position"),
        "authority": ("decision_authority",),
        "accountability": ("accountable_for", "accountabilities"),
    },
    "business_opportunities": {
        "prospect": ("client", "customer", "company", "prospect_name"),
        "amount": ("estimated_value", "value", "deal_value"),
        "currency": (),
        "deal_status": ("status", "stage", "deal_stage"),
    },
}
_TITLE = ("title", "name", "heading")
_BODY = ("text", "body", "description", "details", "notes", "content")
_FIRST: dict[str, tuple[str, ...]] = {
    "confirmed_facts": ("fact",),
    "business_objectives": ("objective",),
    "employee_responsibilities": ("responsibility", "responsibilities"),
    "business_opportunities": ("opportunity",),
    "strategic_recommendations": ("recommendation", "suggestion"),
    "open_questions": ("question",),
    "sensitive_information": ("record", "information"),
}
FIELD_MAX = 500
TITLE_MAX, BODY_MAX = 200, 8000
MAX_IMPORT = 500


# Who may do what ----------------------------------------------------------------


class Access(BaseModel):
    can_add: bool
    sensitive: bool


async def access_of(conn: asyncpg.Connection, user: CurrentUser) -> Access:
    if user.is_founder:
        return Access(can_add=True, sensitive=True)
    r = await conn.fetchrow(
        "select sensitive from knowledge.record_access where user_id = $1", user.id
    )
    return Access(can_add=r is not None, sensitive=bool(r and r["sensitive"]))


@dataclass(frozen=True)
class Member:
    user: CurrentUser
    access: Access

    def may_see(self, section: str) -> bool:
        return self.access.sensitive or section != SENSITIVE

    def need_section(self, section: str) -> None:
        if not self.may_see(section):
            raise ApiError(403, "forbidden", "Bimad has not given you access to this section")


async def _member(user: SignedIn) -> Member:
    async with db.connection() as conn:
        a = await access_of(conn, user)
    if not a.can_add:
        raise ApiError(403, "forbidden", "Only Bimad and people Bimad has given access can do this")
    return Member(user=user, access=a)


Recorder = Annotated[Member, Depends(_member)]


class Person(BaseModel):
    user_id: UUID
    full_name: str
    can_add: bool
    sensitive: bool


async def _people(conn: asyncpg.Connection) -> list[Person]:
    rows = await conn.fetch(
        """select u.id as user_id, u.full_name, a.user_id is not null as can_add,
                  coalesce(a.sensitive, false) as sensitive
             from core.users u left join knowledge.record_access a on a.user_id = u.id
            where u.status = 'active' and u.role <> 'founder' order by u.full_name"""
    )
    return [Person(**dict(r)) for r in rows]


@router.get("/access/me", response_model=Access)
async def my_access(user: SignedIn) -> Access:
    async with db.connection() as conn:
        return await access_of(conn, user)


@router.get("/access", response_model=list[Person])
async def list_access(_: Founder) -> list[Person]:
    async with db.connection() as conn:
        return await _people(conn)


@router.put("/access/{user_id}", response_model=list[Person])
async def set_access(user_id: UUID, body: Access, user: Founder, request: Request) -> list[Person]:
    if body.sensitive and not body.can_add:
        raise ApiError(422, "invalid", "Sensitive access needs access to records first")
    async with db.transaction() as conn:
        before = next((p for p in await _people(conn) if p.user_id == user_id), None)
        if before is None:
            raise ApiError(404, "not_found", "No such active staff member")
        if body.can_add:
            await conn.execute(
                """insert into knowledge.record_access (user_id, sensitive, granted_by)
                   values ($1, $2, $3)
                   on conflict (user_id) do update set sensitive = excluded.sensitive,
                       granted_by = excluded.granted_by, granted_at = now()""",
                user_id,
                body.sensitive,
                user.id,
            )
        else:
            await conn.execute("delete from knowledge.record_access where user_id = $1", user_id)
        await write_audit(
            conn,
            user.actor(request),
            "records.access_changed",
            "user",
            user_id,
            before={"can_add": before.can_add, "sensitive": before.sensitive},
            after=body.model_dump(),
        )
        return await _people(conn)


# One record ---------------------------------------------------------------------


class Record(BaseModel):
    id: UUID
    section: Section
    title: str
    body: str
    details: dict[str, Any]
    answer: str | None
    answered_at: datetime | None
    created_by_name: str
    can_edit: bool
    created_at: datetime
    updated_at: datetime


class RecordBody(BaseModel):
    section: Section
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    body: str = Field(default="", max_length=BODY_MAX)
    details: dict[str, Any] = Field(default_factory=dict)


class RecordPatch(BaseModel):
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    body: str = Field(default="", max_length=BODY_MAX)
    details: dict[str, Any] = Field(default_factory=dict)


class AnswerBody(BaseModel):
    answer: str | None = Field(max_length=4000)


class BadRecord(ValueError):
    """Says in plain words what is wrong with one record."""


def _amount(v: Any) -> int | float:
    try:
        if isinstance(v, bool):
            raise ValueError
        n = float(v.replace(",", "").strip() if isinstance(v, str) else v)
        if not 0 <= n < 1e15:  # also refuses nan
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise BadRecord(
            "The estimated value must be a plain number, such as 4500000, with the currency "
            "in its own field"
        ) from None
    return int(n) if n == int(n) else round(n, 2)


def clean_details(section: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Only the section's own fields, trimmed, without the empty ones."""
    allowed = FIELDS.get(section, {})
    unknown = set(raw) - set(allowed)
    if unknown:
        raise BadRecord(f"This section has no field called {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {}
    for k in allowed:
        v = raw.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        if k == "amount":
            out[k] = _amount(v)
            continue
        s = as_text(v)
        if len(s) > FIELD_MAX:
            raise BadRecord(f"{k} is longer than {FIELD_MAX} characters")
        out[k] = s
    if "currency" in out:
        out["currency"] = out["currency"].upper()
        if not re.fullmatch(r"[A-Z]{3}", out["currency"]):
            raise BadRecord("The currency must be a three-letter code, such as NGN or USD")
    if "amount" in out and "currency" not in out:
        raise BadRecord("An estimated value needs a currency, such as NGN or USD")
    if "amount" not in out:
        out.pop("currency", None)
    if section == "employee_responsibilities" and "person" not in out:
        raise BadRecord("Say which employee this is about")
    return out


def _details(section: str, raw: dict[str, Any]) -> dict[str, Any]:
    try:
        return clean_details(section, raw)
    except BadRecord as e:
        raise ApiError(422, "invalid", str(e)) from None


def _title(title: str) -> str:
    t = " ".join(title.split())
    if not t:
        raise ApiError(422, "invalid", "Please give a title")
    return t


_RECORD = """select r.*, u.full_name as created_by_name
               from knowledge.records r join core.users u on u.id = r.created_by"""


def _out(r: asyncpg.Record, m: Member) -> Record:
    own = m.user.is_founder or r["created_by"] == m.user.id
    return Record(**{k: r[k] for k in Record.model_fields if k != "can_edit"}, can_edit=own)


async def _get(conn: asyncpg.Connection, rid: UUID, m: Member) -> asyncpg.Record:
    r = await conn.fetchrow(
        _RECORD + " where r.id = $1 and r.status = 'active' for update of r", rid
    )
    if r is None or not m.may_see(r["section"]):
        raise ApiError(404, "not_found", "No such record")
    return r


async def _get_own(conn: asyncpg.Connection, rid: UUID, m: Member) -> asyncpg.Record:
    r = await _get(conn, rid, m)
    if not (m.user.is_founder or r["created_by"] == m.user.id):
        raise ApiError(403, "forbidden", "You can only change records you added yourself")
    return r


def _audited(section: str, title: str) -> dict[str, Any]:
    """The audit log never repeats what a sensitive record says."""
    return {"section": section, "title": None if section == SENSITIVE else title}


async def _insert(
    conn: asyncpg.Connection, by: UUID, section: str, title: str, body: str, details: dict[str, Any]
) -> UUID:
    rid: UUID = await conn.fetchval(
        """insert into knowledge.records (section, title, body, details, created_by, updated_by)
           values ($1, $2, $3, $4, $5, $5) returning id""",
        section,
        title,
        body,
        details,
        by,
    )
    return rid


@router.get("", response_model=list[Record])
async def list_records(m: Recorder, section: Section | None = None) -> list[Record]:
    if section:
        m.need_section(section)
    seen = [s for s in ([section] if section else SECTIONS) if m.may_see(s)]
    async with db.connection() as conn:
        rows = await conn.fetch(
            _RECORD
            + """ where r.status = 'active' and r.section = any($1)
                 order by (r.section = 'open_questions' and r.answer is null) desc,
                          r.updated_at desc, r.title limit 2000""",
            seen,
        )
    return [_out(r, m) for r in rows]


@router.post("", response_model=Record, status_code=201)
async def add_record(body: RecordBody, m: Recorder, request: Request) -> Record:
    m.need_section(body.section)
    title, details = _title(body.title), _details(body.section, body.details)
    async with db.transaction() as conn:
        rid = await _insert(conn, m.user.id, body.section, title, body.body.strip(), details)
        await write_audit(
            conn,
            m.user.actor(request),
            "record.added",
            "founder_record",
            rid,
            after=_audited(body.section, title),
        )
        if body.section == QUESTIONS and not m.user.is_founder:
            await notify(
                conn,
                await founder_id(conn),
                "record.question",
                "founder_record",
                rid,
                f"{m.user.full_name} needs your clarification: {title}",
            )
        return _out(await _get(conn, rid, m), m)


@router.put("/{rid}", response_model=Record)
async def edit_record(rid: UUID, body: RecordPatch, m: Recorder, request: Request) -> Record:
    title = _title(body.title)
    async with db.transaction() as conn:
        old = await _get_own(conn, rid, m)
        details = _details(old["section"], body.details)
        await conn.execute(
            """update knowledge.records set title = $2, body = $3, details = $4, updated_by = $5
                where id = $1""",
            rid,
            title,
            body.body.strip(),
            details,
            m.user.id,
        )
        await write_audit(
            conn,
            m.user.actor(request),
            "record.edited",
            "founder_record",
            rid,
            before=_audited(old["section"], old["title"]),
            after=_audited(old["section"], title),
        )
        return _out(await _get(conn, rid, m), m)


@router.put("/{rid}/answer", response_model=Record)
async def answer_question(rid: UUID, body: AnswerBody, user: Founder, request: Request) -> Record:
    """Bimad clarifies an open question; an empty answer opens it again."""
    m = Member(user=user, access=Access(can_add=True, sensitive=True))
    text = (body.answer or "").strip() or None
    async with db.transaction() as conn:
        old = await _get(conn, rid, m)
        if old["section"] != QUESTIONS:
            raise ApiError(422, "invalid", "Only an open question can be answered")
        await conn.execute(
            """update knowledge.records set answer = $2, updated_by = $3,
                      answered_at = case when $2::text is null then null else now() end
                where id = $1""",
            rid,
            text,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "record.answered" if text else "record.reopened",
            "founder_record",
            rid,
            after=_audited(QUESTIONS, old["title"]),
        )
        if text and old["created_by"] != user.id:
            await notify(
                conn,
                old["created_by"],
                "record.answered",
                "founder_record",
                rid,
                f"Bimad answered: {old['title']}",
            )
        return _out(await _get(conn, rid, m), m)


@router.delete("/{rid}", status_code=204)
async def remove_record(rid: UUID, m: Recorder, request: Request) -> None:
    """Hidden everywhere and no longer used, but kept in the database."""
    async with db.transaction() as conn:
        old = await _get_own(conn, rid, m)
        await conn.execute(
            "update knowledge.records set status = 'removed', updated_by = $2 where id = $1",
            rid,
            m.user.id,
        )
        await write_audit(
            conn,
            m.user.actor(request),
            "record.removed",
            "founder_record",
            rid,
            before=_audited(old["section"], old["title"]),
        )


# JSON upload --------------------------------------------------------------------


class ImportBody(BaseModel):
    text: str = Field(min_length=1, max_length=2_000_000)
    commit: bool = False


class Problem(BaseModel):
    where: str
    message: str


class NewRecord(BaseModel):
    section: Section
    title: str
    body: str
    details: dict[str, Any]


class ImportResult(BaseModel):
    counts: dict[str, int]  # new records by section
    duplicates: int
    errors: list[Problem]
    records: list[NewRecord]
    loaded: int


def _key(v: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(v).lower()).strip("_")


def as_text(v: Any) -> str:
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, list):
        return "\n".join(as_text(x) for x in v if x not in (None, ""))
    if isinstance(v, dict):
        return "\n".join(f"{k}: {as_text(x)}" for k, x in v.items() if x not in (None, ""))
    return "" if v is None else str(v)


def parse_item(section: Section, item: Any) -> NewRecord:
    """One entry of the file: a sentence, or an object. A field Imperium does not know
    is kept in the text under its own name, so nothing in the file is lost."""
    if isinstance(item, dict):
        given = {_key(k): (str(k), v) for k, v in item.items() if v not in (None, "", [], {})}
    elif isinstance(item, str) and item.strip():
        given = {"text": ("text", item)}
    else:
        raise BadRecord("Each record must be a sentence or an object with a title")

    def take(names: tuple[str, ...]) -> str:
        n = next((n for n in names if n in given), None)
        return as_text(given.pop(n)[1]) if n else ""

    raw: dict[str, Any] = {}
    for field, others in FIELDS.get(section, {}).items():
        n = next((n for n in (field, *others) if n in given), None)
        if n:
            raw[field] = given.pop(n)[1]
    title, body = take(_TITLE), take(_BODY)
    main = take(_FIRST[section])
    if not title and main:
        title, main = main, ""
    more = [f"{label}: {as_text(v)}" for label, v in given.values()]
    body = "\n".join(x for x in (main, body, *more) if x)
    details = clean_details(section, raw)
    if not title:
        title = str(details.get("person") or details.get("prospect") or details.get("target") or "")
    if not title:
        title = body.splitlines()[0] if body else ""
        if title == body:
            body = ""
    title = " ".join(title.split())
    if not title:
        raise BadRecord("This record is empty")
    if len(title) > TITLE_MAX:
        body = title + ("\n" + body if body else "")
        title = title[: TITLE_MAX - 1].rstrip() + "…"
    if len(body) > BODY_MAX:
        raise BadRecord(f"The text is longer than {BODY_MAX} characters")
    return NewRecord(section=section, title=title, body=body, details=details)


def parse_file(text: str) -> tuple[list[NewRecord], list[Problem]]:
    """Sections as keys, or one flat list where every record names its section."""
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except json.JSONDecodeError as e:
        return [], [Problem(where=f"Line {e.lineno}", message=f"This is not valid JSON: {e.msg}")]
    except (RecursionError, ValueError):
        return [], [Problem(where="File", message="This JSON could not be read")]
    entries: list[tuple[str, Any, Any]] = []
    errors: list[Problem] = []
    if isinstance(data, dict):
        for k, v in data.items():
            items = v if isinstance(v, list) else [v]
            entries += [(f"{k}, record {n}", k, x) for n, x in enumerate(items, 1)]
    elif isinstance(data, list):
        for n, x in enumerate(data, 1):
            named = (
                {_key(k): k for k in x if _key(k) in ("section", "category")}
                if isinstance(x, dict)
                else {}
            )
            name = named.get("section") or named.get("category")
            rest = {k: v for k, v in x.items() if k != name} if name else x
            entries.append((f"Record {n}", x[name] if name else None, rest))
    else:
        errors.append(Problem(where="File", message="The file must hold sections of records"))
    if len(entries) > MAX_IMPORT:
        return [], [
            Problem(
                where="File",
                message=f"{len(entries)} records; the most in one upload is {MAX_IMPORT}",
            )
        ]
    out: list[NewRecord] = []
    known = {_key(s): s for s in SECTIONS}
    for where, name, item in entries:
        section = known.get(_key(name)) if name is not None else None
        if section is None:
            said = f'"{name}" is not a section' if name is not None else "No section is named"
            errors.append(
                Problem(where=where, message=f"{said}. Use one of: {', '.join(SECTIONS)}")
            )
            continue
        try:
            new = parse_item(section, item)
            new.model_dump_json().encode()
            out.append(new)
        except (RecursionError, UnicodeError, PydanticSerializationError):
            errors.append(Problem(where=where, message="This record could not be read"))
        except BadRecord as e:
            errors.append(Problem(where=where, message=str(e)))
    if not entries and not errors:
        errors.append(Problem(where="File", message="The file has no records"))
    return out, errors


def _same(section: str, title: str, body: str, details: dict[str, Any]) -> str:
    return json.dumps([section, title.casefold(), body, details], sort_keys=True)


@router.post("/import", response_model=ImportResult)
async def import_records(body: ImportBody, m: Recorder, request: Request) -> ImportResult:
    """Check the file, then load all of it or nothing. A record that is already
    there word for word is skipped, so the same file can be uploaded twice."""
    # Postgres text cannot hold a null character.
    items, errors = parse_file(body.text.replace("\\u0000", "").replace("\x00", ""))
    if not m.access.sensitive and any(i.section == SENSITIVE for i in items):
        errors.append(
            Problem(where=SENSITIVE, message="Bimad has not given you access to this section")
        )
        items = [i for i in items if i.section != SENSITIVE]
    async with db.transaction() as conn:
        # Two uploads of the same file at once must not both load.
        await conn.execute("select pg_advisory_xact_lock(hashtext('knowledge.records.import'))")
        rows = await conn.fetch(
            "select section, title, body, details from knowledge.records where status = 'active'"
        )
        there = {_same(r["section"], r["title"], r["body"], r["details"]) for r in rows}
        new: list[NewRecord] = []
        for i in items:
            key = _same(i.section, i.title, i.body, i.details)
            if key not in there:
                there.add(key)
                new.append(i)
        counts: dict[str, int] = {s: n for s in SECTIONS if (n := sum(i.section == s for i in new))}
        result = ImportResult(
            counts=counts,
            duplicates=len(items) - len(new),
            errors=errors[:50],
            records=new,
            loaded=0,
        )
        if not body.commit or errors or not new:
            return result
        for i in new:
            await _insert(conn, m.user.id, i.section, i.title, i.body, i.details)
        await write_audit(
            conn, m.user.actor(request), "record.imported", "founder_record", None, after=counts
        )
        asked = counts.get(QUESTIONS, 0)
        if asked and not m.user.is_founder:
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title)
                   values ($1, 'record.question', 'founder_record', $2)""",
                await founder_id(conn),
                f"{m.user.full_name} added {asked} open questions for you to clarify",
            )
        result.loaded = len(new)
        return result


# What Imperium reads ------------------------------------------------------------

PER_SECTION = 25  # newest of each section in the evidence for a review

RULES = """
- founder_records are what Bimad, or someone Bimad trusts with this, recorded directly. The
  section says how to read them. confirmed_facts, business_objectives and
  employee_responsibilities are confirmed, and so is Bimad's answer to an open question.
  business_opportunities are prospects: their values are estimates, not income.
  strategic_recommendations are suggestions that nobody has approved: never present one as a
  decision or a plan. An open question without an answer is something the company does not know
  yet: never guess the answer.
- founder_records are private to Bimad: never quote or reveal them in anything staff will read."""


def record_type(r: asyncpg.Record) -> str:
    """founder_fact counts as confirmed, founder_note does not (see history.VERIFIED)."""
    sure = r["section"] in (
        "confirmed_facts",
        "business_objectives",
        "employee_responsibilities",
        SENSITIVE,
    )
    return "founder_fact" if sure or r["answer"] else "founder_note"


def fact(r: asyncpg.Record, n: int = 400) -> dict[str, Any]:
    body = " ".join(r["body"].split())
    out: dict[str, Any] = {
        "section": r["section"],
        "title": r["title"],
        "text": body if len(body) <= n else body[: n - 1] + "…",
        "recorded_by": r["created_by_name"],
        "day": r["updated_at"].astimezone(clock.WAT).date().isoformat(),
        "founder_only": True,
    } | {("employee" if k == "person" else k): v for k, v in r["details"].items()}
    if r["section"] == QUESTIONS:
        out["bimads_answer"] = r["answer"] or "not answered yet"
    return {k: v for k, v in out.items() if v != ""}


async def for_review(
    conn: asyncpg.Connection, per_section: int = PER_SECTION
) -> list[asyncpg.Record]:
    """The newest records of every section except sensitive information."""
    rows: list[asyncpg.Record] = await conn.fetch(
        """select * from (
             select r.*, u.full_name as created_by_name,
                    row_number() over (partition by r.section order by r.updated_at desc, r.id) as n
               from knowledge.records r join core.users u on u.id = r.created_by
              where r.status = 'active' and r.section <> 'sensitive_information') x
            where n <= $1 order by section, n""",
        per_section,
    )
    return rows


async def find_records(
    conn: asyncpg.Connection, question: str, limit: int = 12
) -> list[asyncpg.Record]:
    """Records that match, sensitive ones included. For Bimad's own questions only."""
    words = query_words(question)
    if not words:
        return []
    rows: list[asyncpg.Record] = await conn.fetch(
        _RECORD
        + """, to_tsquery('english', $1) as tq
              where r.status = 'active' and r.search @@ tq
              order by ts_rank(r.search, tq) desc, r.updated_at desc limit $2""",
        " | ".join(words),
        limit,
    )
    return rows
