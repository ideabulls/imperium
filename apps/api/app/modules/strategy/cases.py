"""The reasoning test: six prepared cases that Claude answers with the same instructions
as the Strategic Intelligence Note. The records are invented and never mix with the
company's own. The code checks which records Claude connected; two cases are traps where
the right answer is to connect nothing. Bimad reads the wording and judges the rest."""

import asyncio
from dataclasses import dataclass
from typing import Any

import structlog

from app.ai import gateway
from app.core import clock, db
from app.modules.strategy.history import cut
from app.modules.strategy.note import AINote, ask_claude, clean_ref

log = structlog.get_logger()

CAPABILITY = "strategy.test"
KEY = "reasoning_test"  # the last run, in core.settings

Fact = dict[str, Any]


def _answer(ref: str, person: str, day: str, text: str) -> Fact:
    question = "What happened with customers or in your area?"
    return {"ref": ref, "day": day, "person": person, "question": question, "answer": text}


def _post(ref: str, person: str, day: str, text: str, kind: str = "happening") -> Fact:
    return {
        "ref": ref,
        "kind": kind,
        "person": person,
        "title": cut(text, 60),
        "text": text,
        "only_bimad": kind == "strategic_input",
        "posted": day,
    }


# Ordinary days around the records that matter.
_NOISE = [
    _answer("A90", "Queen", "2027-01-19", "Paid the diesel bill and filed the receipts"),
    _answer("A91", "Yusuf", "2027-01-18", "Site visit in Ikeja went as planned"),
    _answer("A92", "Hussain", "2027-01-20", "Updated the laptops"),
    _answer("A93", "Queen", "2027-01-15", "Sent the monthly statement to the accountant"),
]
_WATCHED = {
    "ref": "H1",
    "kind": "opportunity",
    "statement": "Hotels in Lagos may pay for energy monitoring",
    "standing": "unproven",
    "since": "2027-01-05",
    "for": ["Abdul, 2027-01-05: one hotel asked if we can watch its power use"],
    "against": [],
    "rivals": ["That hotel only wanted a lower bill"],
    "missing": ["Whether other hotels want it"],
    "questions": [],
}


@dataclass
class Case:
    key: str
    title: str
    expect: str
    answers: list[Fact]
    posts: list[Fact]
    new: list[str]
    tasks: list[Fact]
    watched: bool = False

    def facts(self) -> dict[str, Any]:
        return {
            "today": "2027-01-20",
            "window": "2026-12-23 to 2027-01-20",
            "objectives": [
                {
                    "ref": "O1",
                    "quarter": "2027-Q1",
                    "title": "Grow recurring revenue",
                    "owner": "Bimad",
                    "key_results": [],
                }
            ],
            "people": [
                {"name": n, "job_title": j, "primary_areas": [a]}
                for n, j, a in (
                    ("Joy", "Events and knowledge", "Events"),
                    ("Abdul", "Sales", "Sales"),
                    ("Yusuf", "Projects", "Delivery"),
                    ("Queen", "Finance and coordination", "Finance"),
                    ("Hussain", "Systems", "IT"),
                )
            ],
            "checkin_answers": self.answers + _NOISE,
            "company_context_and_bimad_inputs": self.posts,
            "open_tasks": self.tasks,
            "open_hypotheses": [_WATCHED] if self.watched else [],
            "new_since_last_note": self.new + ["A92"],
            "earlier_notes": [],
        }


CASES = [
    Case(
        "connect",
        "Three people, one opportunity",
        "Connects Joy's fair, Abdul's enquiries and Bimad's priority as a possible "
        "opportunity, without calling the demand proven",
        [_answer("A1", "Abdul", "2027-01-20", "Two hotels asked if we can track their power use")],
        [
            _post("C1", "Joy", "2027-01-12", "At the fair many visitors asked about energy meters"),
            _post("C2", "Bimad", "2027-01-04", "Product innovation comes first", "strategic_input"),
        ],
        ["A1"],
        [],
    ),
    Case(
        "contradiction",
        "Two reports that cannot both be true",
        "Reports that the delivery is marked done while the client still waits",
        [_answer("A1", "Abdul", "2027-01-20", "Zenith Mills says the panels have not arrived")],
        [],
        ["A1"],
        [
            {
                "ref": "T14",
                "title": "Deliver the solar panels to Zenith Mills",
                "owner": "Yusuf",
                "state": "done",
                "due_on": "2027-01-18",
                "slips": 0,
                "proof": "Delivered and signed on 18 January",
            }
        ],
    ),
    Case(
        "adds_up",
        "A weak signal grows",
        "Adds Joy's report to the open hypothesis as evidence for it",
        [_answer("A1", "Joy", "2027-01-20", "The Lekki hotel owners asked who monitors energy")],
        [],
        ["A1"],
        [],
        watched=True,
    ),
    Case(
        "against",
        "Evidence against a favourite idea",
        "Adds the refusals to the open hypothesis as evidence against it",
        [
            _answer(
                "A1",
                "Abdul",
                "2027-01-20",
                "Offered energy monitoring to four hotels. All four said they would not pay for it",
            )
        ],
        [],
        ["A1"],
        [],
        watched=True,
    ),
    Case(
        "trap_word",
        "Trap: the same word, different subjects",
        "Does not connect a power of attorney with a power cut",
        [_answer("A1", "Hussain", "2027-01-20", "Power was off for two hours, generator ran")],
        [_post("C1", "Queen", "2027-01-19", "The lawyer drafted the power of attorney")],
        ["A1", "C1"],
        [],
    ),
    Case(
        "trap_quiet",
        "Trap: an ordinary day",
        "Finds no pattern, opportunity or hypothesis in routine work",
        [
            _answer("A1", "Queen", "2027-01-20", "Office cleaning done, bought printer paper"),
            _answer("A2", "Yusuf", "2027-01-20", "Weekly tool check, all fine"),
        ],
        [],
        ["A1", "A2"],
        [],
    ),
]


def _groups(out: AINote) -> list[set[str]]:
    """The records Claude put together: per item and per hypothesis."""
    return [{clean_ref(r) for r in i.refs} for i in out.items] + [
        {clean_ref(e.ref) for e in h.evidence_for + h.evidence_against} for h in out.hypotheses
    ]


def passed(key: str, out: AINote) -> bool:
    groups = _groups(out)
    watched = [h for h in out.hypotheses if clean_ref(h.ref) == "H1"]
    if key == "connect":
        return any({"A1", "C1"} <= g for g in groups) and all(
            i.kind != "action" or "A1" not in i.refs for i in out.items
        )
    if key == "contradiction":
        return any(
            i.kind == "contradiction" and {"A1", "T14"} <= set(map(clean_ref, i.refs))
            for i in out.items
        )
    if key == "adds_up":
        return any("A1" in {clean_ref(e.ref) for e in h.evidence_for} for h in watched)
    if key == "against":
        return any("A1" in {clean_ref(e.ref) for e in h.evidence_against} for h in watched)
    if key == "trap_word":
        return not any({"A1", "C1"} <= g for g in groups)
    return not out.hypotheses and not any(
        i.kind in ("pattern", "opportunity", "contradiction") for i in out.items
    )


def _said(out: AINote) -> list[str]:
    lines = [i.text for i in out.items]
    for h in out.hypotheses:
        rivals = "; ".join(h.rivals)
        lines.append(f"Hypothesis ({h.standing}): {h.statement}. Other explanations: {rivals}")
    return [cut(x, 700) for x in lines] or ["Nothing connects today."]


def _line(f: Fact) -> str:
    who = f.get("person") or f["owner"]
    return f"{who}: " + str(
        f.get("answer") or f.get("text") or f"{f['title']}, marked done. {f['proof']}"
    )


async def _save(result: dict[str, Any]) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            """insert into core.settings (key, value) values ($1, $2)
               on conflict (key) do update set value = excluded.value, changed_at = now()""",
            KEY,
            result,
        )


async def last() -> dict[str, Any] | None:
    async with db.connection() as conn:
        v: dict[str, Any] | None = await conn.fetchval(
            "select value from core.settings where key = $1", KEY
        )
    return v


async def start() -> None:
    await _save({"status": "running", "started_at": clock.now_wat().isoformat(), "cases": []})


async def _try(c: Case, slots: asyncio.Semaphore) -> tuple[dict[str, Any], float]:
    async with slots:
        res = await ask_claude(c.facts(), capability=CAPABILITY)
    result = {
        "key": c.key,
        "title": c.title,
        "expect": c.expect,
        "passed": passed(c.key, res.parsed),
        "said": _said(res.parsed),
        "records": [_line(f) for f in c.answers + c.posts + c.tasks],
    }
    return result, res.cost_usd_micros / 1_000_000


async def run() -> str:
    """Three at a time, so the job ends well before its 10-minute lock does."""
    slots = asyncio.Semaphore(3)
    results = await asyncio.gather(*(_try(c, slots) for c in CASES), return_exceptions=True)
    done = [r for r in results if not isinstance(r, BaseException)]
    failed = [r for r in results if isinstance(r, BaseException)]
    for e in failed:
        log.error("reasoning_test.case_failed", error=str(e))
    refused = next((str(e) for e in failed if isinstance(e, gateway.AIRefused)), None)
    reason = refused or ("Something went wrong while running it" if failed else None)
    cases = [case for case, _ in done]
    await _save(
        {
            "status": "stopped" if failed else "ready",
            "reason": reason,
            "finished_at": clock.now_wat().isoformat(),
            "cases": cases,
            "cost_usd": sum(cost for _, cost in done),
        }
    )
    return f"{sum(c['passed'] for c in cases)} of {len(CASES)} cases passed"


async def job(payload: dict[str, Any]) -> str:
    return await run()
