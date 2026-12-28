"""What a year plan contains, and the arithmetic. Claude writes words and assumptions;
every total, label and target amount is worked out here."""

import math
from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.strategy.history import VERIFIED
from app.modules.strategy.note import clean_ref

# Lists of labelled statements in every strategy and line.
STATEMENTS = (
    "justification",
    "revenue_objectives",
    "sales_objectives",
    "market_development",
    "product_priorities",
    "financial_requirements",
    "resource_requirements",
    "dependencies",
    "expected_results",
)
ScenarioKey = Literal["realistic", "base", "aggressive"]
SCENARIOS: tuple[ScenarioKey, ...] = ("realistic", "base", "aggressive")
QUARTERS = ("Q1", "Q2", "Q3", "Q4")


# What Claude returns ------------------------------------------------------------------


class AIStatement(BaseModel):
    text: str
    kind: Literal["fact", "recommendation", "assumption", "needs_clarification"]
    refs: list[str] = Field(description="refs of the records behind it; empty if none")


class AIKpi(BaseModel):
    name: str
    target: float
    unit: str
    how_measured: str


class AIDeadline(BaseModel):
    what: str
    due_on: str = Field(description="YYYY-MM-DD, inside the period")


class AIRisk(BaseModel):
    risk: str
    mitigation: str


class AIPerson(BaseModel):
    name: str = Field(description="a name from the people list")
    responsibility: str


class AIStrategy(BaseModel):
    title: str
    summary: str
    justification: list[AIStatement]
    revenue_objectives: list[AIStatement]
    sales_objectives: list[AIStatement]
    market_development: list[AIStatement]
    product_priorities: list[AIStatement]
    financial_requirements: list[AIStatement]
    resource_requirements: list[AIStatement]
    dependencies: list[AIStatement]
    expected_results: list[AIStatement]
    kpis: list[AIKpi]
    deadlines: list[AIDeadline]
    risks: list[AIRisk]
    owner: str = Field(description="the one accountable person, from the people list")
    responsible: list[AIPerson]


class AILineBody(BaseModel):
    title: str
    summary: str
    justification: list[AIStatement]
    sales_objectives: list[AIStatement]
    product_priorities: list[AIStatement]
    expected_results: list[AIStatement]
    kpis: list[AIKpi]
    deadlines: list[AIDeadline]
    risks: list[AIRisk]
    owner: str = Field(description="the one accountable person, from the people list")


class AILine(AILineBody):
    country: str
    division: str = Field(description="the division key")
    share_pct: float = Field(description="share of the quarter's revenue target, 0 to 100")


class AIScenario(BaseModel):
    key: ScenarioKey
    revenue_q1: float
    revenue_q2: float
    revenue_q3: float
    revenue_q4: float
    average_deal: float = Field(description="assumed average value of one signed contract")
    win_rate_pct: float = Field(description="assumed share of proposals that are signed")
    meetings_per_proposal: float
    assumptions: list[AIStatement]
    sales_activity: list[str] = Field(description="what the team must do to reach it")


class AIContradiction(BaseModel):
    what: str
    refs: list[str]


class AIYear(BaseModel):
    scenarios: list[AIScenario]
    strategy: AIStrategy
    questions: list[str] = Field(description="what only Bimad can answer; at most 8")
    contradictions: list[AIContradiction]


class AIHalves(BaseModel):
    h1: AIStrategy
    h2: AIStrategy


class AIQuarter(BaseModel):
    strategy: AIStrategy
    lines: list[AILine]


# What is kept and shown ---------------------------------------------------------------

Label = Literal["verified", "approved", "recommendation", "assumption", "clarify", "founder"]


class Statement(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    label: Label
    sources: list[str] = []


class Kpi(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    target: float
    unit: str = Field(max_length=60)
    how_measured: str = Field(max_length=500)


class Deadline(BaseModel):
    what: str = Field(min_length=1, max_length=300)
    due_on: date | None = None


class Risk(BaseModel):
    risk: str = Field(min_length=1, max_length=500)
    mitigation: str = Field(max_length=500)


class Person(BaseModel):
    user_id: UUID | None = None
    name: str
    responsibility: str


class Target(BaseModel):
    amount: float = Field(ge=0)
    currency: str
    label: Literal["approved", "recommendation", "founder"]


class Content(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(max_length=2000)
    revenue_target: Target
    justification: list[Statement] = []
    revenue_objectives: list[Statement] = []
    sales_objectives: list[Statement] = []
    market_development: list[Statement] = []
    product_priorities: list[Statement] = []
    financial_requirements: list[Statement] = []
    resource_requirements: list[Statement] = []
    dependencies: list[Statement] = []
    expected_results: list[Statement] = []
    kpis: list[Kpi] = []
    deadlines: list[Deadline] = []
    risks: list[Risk] = []
    responsible: list[Person] = []
    # The name Claude gave when nobody with an account matches it.
    unmatched_owner: str | None = None


def period_days(period: str) -> tuple[date, date]:
    """First and last day of '2027', '2027-H1' or '2027-Q3'."""
    year = int(period[:4])
    part = period[5:]
    first, months = 1, 12
    if part.startswith("H"):
        first, months = 1 + 6 * (int(part[1]) - 1), 6
    elif part.startswith("Q"):
        first, months = 1 + 3 * (int(part[1]) - 1), 3
    last = first + months - 1
    end = (
        date(year, 12, 31)
        if last == 12
        else date.fromordinal(date(year, last + 1, 1).toordinal() - 1)
    )
    return date(year, first, 1), end


def label(kind: str, refs: list[str], sources: dict[str, dict[str, Any]]) -> Label:
    """A fact counts as verified only when it cites a record Bimad confirmed."""
    if kind == "recommendation":
        return "recommendation"
    if kind == "needs_clarification":
        return "clarify"
    if kind == "fact":
        cited = [sources[r] for r in refs]
        if any(s["record"] in ("plan_target", "objective") for s in cited):
            return "approved"
        if any(s["record"] in VERIFIED or s["record"] == "plan_figure" for s in cited):
            return "verified"
    return "assumption"


def statements(
    raw: list[AIStatement], sources: dict[str, dict[str, Any]], most: int = 8
) -> list[Statement]:
    out = []
    for s in raw[:most]:
        text = " ".join(s.text.split())[:1500]
        if not text:
            continue
        refs = [r for r in dict.fromkeys(clean_ref(r) for r in s.refs) if r in sources]
        out.append(Statement(text=text, label=label(s.kind, refs, sources), sources=refs))
    return out


def _deadline(d: AIDeadline, period: str) -> Deadline:
    first, last = period_days(period)
    try:
        due: date | None = date.fromisoformat(d.due_on)
    except ValueError:
        due = None
    # A date outside the period is left empty for Bimad to set, not moved.
    inside = due is not None and first <= due <= last
    return Deadline(
        what=d.what.strip()[:300] or "Deadline",
        due_on=due if inside else None,
    )


def to_content(
    ai: AIStrategy | AILineBody,
    period: str,
    target: Target,
    sources: dict[str, dict[str, Any]],
    staff: dict[str, UUID],
) -> tuple[Content, UUID | None]:
    """Claude's answer as it is kept, and the accountable person's id."""
    owner = staff.get(ai.owner.strip().lower())
    people = ai.responsible if isinstance(ai, AIStrategy) else []
    c = Content(
        title=ai.title.strip()[:200] or period,
        summary=ai.summary.strip()[:2000],
        revenue_target=target,
        kpis=[
            Kpi(
                name=k.name.strip()[:200] or "KPI",
                target=k.target,
                unit=k.unit.strip()[:60],
                how_measured=k.how_measured.strip()[:500],
            )
            for k in ai.kpis[:8]
        ],
        deadlines=[_deadline(d, period) for d in ai.deadlines[:10]],
        risks=[
            Risk(risk=r.risk.strip()[:500], mitigation=r.mitigation.strip()[:500])
            for r in ai.risks[:6]
            if r.risk.strip()
        ],
        responsible=[
            Person(
                user_id=staff.get(p.name.strip().lower()),
                name=p.name.strip()[:120],
                responsibility=p.responsibility.strip()[:400],
            )
            for p in people[:12]
        ],
        unmatched_owner=None if owner else ai.owner.strip()[:120] or None,
        **{f: statements(getattr(ai, f, []), sources) for f in STATEMENTS},
    )
    return c, owner


# Arithmetic ---------------------------------------------------------------------------


class BadScenarios(ValueError):
    pass


def scenarios(
    raw: list[AIScenario],
    figures: dict[str, dict[str, Any]],
    year: int,
    sources: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """The three scenarios with totals, profit and the sales work they need. The base case
    carries any quarter target Bimad approved; profit is left out until project costs
    are known."""
    by_key = {s.key: s for s in raw}
    if set(by_key) != set(SCENARIOS):
        raise BadScenarios("Claude did not return the three scenarios")

    def amount(key: str, period: str) -> float | None:
        f = figures.get(f"{key}:{period}")
        return None if f is None else float(f["amount"])

    y = str(year)
    monthly = amount("monthly_operating_costs", y)
    last = amount("last_year_revenue", y)
    last_costs = amount("last_year_project_costs", y)
    share = last_costs / last if last and last_costs is not None else None
    out: list[dict[str, Any]] = []
    for key in SCENARIOS:
        s = by_key[key]
        q = [s.revenue_q1, s.revenue_q2, s.revenue_q3, s.revenue_q4]
        if key == "base":
            q = [
                v if (t := amount("revenue_target", f"{y}-{name}")) is None else t
                for name, v in zip(QUARTERS, q, strict=True)
            ]
        if min(q) < 0 or s.average_deal <= 0 or not 0 < s.win_rate_pct <= 100:
            raise BadScenarios("A scenario has numbers that cannot be used")
        q = [round(v, 2) for v in q]
        revenue = round(sum(q), 2)
        deals = math.ceil(revenue / s.average_deal)
        proposals = math.ceil(deals * 100 / s.win_rate_pct)
        costs = None if monthly is None else round(monthly * 12, 2)
        project = None if share is None else round(revenue * share, 2)
        out.append(
            {
                "key": key,
                "quarters": dict(zip(QUARTERS, q, strict=True)),
                "revenue": revenue,
                "times_last_year": round(revenue / last, 1) if last else None,
                "operating_costs": costs,
                "project_costs": project,
                "profit": round(revenue - project - costs, 2)
                if project is not None and costs is not None
                else None,
                "average_deal": s.average_deal,
                "win_rate_pct": s.win_rate_pct,
                "deals": deals,
                "proposals": proposals,
                "meetings": math.ceil(proposals * max(s.meetings_per_proposal, 0)),
                "assumptions": [
                    a.model_dump(mode="json") for a in statements(s.assumptions, sources)
                ],
                "sales_activity": [a.strip()[:400] for a in s.sales_activity[:8] if a.strip()],
            }
        )
    if not out[0]["revenue"] <= out[1]["revenue"] <= out[2]["revenue"]:
        raise BadScenarios("The scenarios are not in order from realistic to aggressive")
    return out


def targets(
    base: dict[str, Any], figures: dict[str, dict[str, Any]], year: int, currency: str
) -> dict[str, Target]:
    """The target for every period: approved where Bimad set one, otherwise the base case."""
    q = base["quarters"]
    sums = {f"{year}-{k}": q[k] for k in QUARTERS}
    sums[f"{year}-H1"] = q["Q1"] + q["Q2"]
    sums[f"{year}-H2"] = q["Q3"] + q["Q4"]
    sums[str(year)] = base["revenue"]
    out = {}
    for period, value in sums.items():
        f = figures.get(f"revenue_target:{period}")
        out[period] = (
            Target(amount=float(f["amount"]), currency=currency, label="approved")
            if f
            else Target(amount=round(value, 2), currency=currency, label="recommendation")
        )
    return out


def split(total: float, shares: list[float]) -> list[float]:
    """The total divided by the shares, to the cent."""
    shares = [max(s, 0.0) for s in shares]
    whole = sum(shares)
    if whole <= 0:
        shares, whole = [1.0] * len(shares), float(len(shares))
    out = [round(total * s / whole, 2) for s in shares]
    if out:
        big = out.index(max(out))
        out[big] = round(out[big] + total - sum(out), 2)
    return out


def checks(items: list[dict[str, Any]]) -> list[str]:
    """Targets that do not add up, in plain words."""

    def money(i: dict[str, Any]) -> float:
        return float(i["content"]["revenue_target"]["amount"])

    tops = {i["period"]: i for i in items if i["kind"] == "strategy"}
    out = []
    for period, top in sorted(tops.items()):
        year, part = period[:4], period[5:]
        below: list[dict[str, Any]] = []
        what = "quarters"
        if not part:
            below = [tops[p] for k in QUARTERS if (p := f"{year}-{k}") in tops]
        elif part in ("H1", "H2"):
            pair = ("Q1", "Q2") if part == "H1" else ("Q3", "Q4")
            below = [tops[p] for k in pair if (p := f"{year}-{k}") in tops]
        else:
            below = [i for i in items if i["kind"] == "line" and i["period"] == period]
            what = "country lines"
        total = sum(money(i) for i in below)
        if below and abs(total - money(top)) >= 1:
            cur = top["content"]["revenue_target"]["currency"]
            out.append(
                f"{period}: the {what} add up to {cur} {total:,.0f}, "
                f"but the target is {cur} {money(top):,.0f}."
            )
    return out
