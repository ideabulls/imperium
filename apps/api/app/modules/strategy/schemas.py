"""Strategy proposal body (capability strategy.propose) and initiative views.

A proposal is an ai.drafts row whose body follows StrategyProposal. Bimad can
edit any field in the queue before approving; approval validates the edited
body again, so the rules below hold whatever the AI wrote."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

Category = Literal[
    "new_business",
    "growth_opportunity",
    "operational_improvement",
    "revenue_improvement",
    "cost_reduction",
    "customer_acquisition",
    "strategic_partnership",
    "corrective_action",
]
Effort = Literal["small", "medium", "large"]


class Money(BaseModel):
    amount: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    basis: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _currency(self) -> "Money":
        if self.amount is not None and self.currency is None:
            raise ValueError("An amount needs its currency")
        return self


class Cost(Money):
    staff_days: Decimal | None = Field(default=None, ge=0)


class Risk(BaseModel):
    risk: str = Field(min_length=3, max_length=500)
    mitigation: str = Field(min_length=3, max_length=500)


class Challenge(BaseModel):
    assumption: str = Field(min_length=3, max_length=500)
    evidence: str = Field(min_length=3, max_length=1000)
    alternative: str = Field(min_length=3, max_length=1000)


class Evidence(BaseModel):
    """`record` and `id` name the real record, so evidence can be traced later.
    Both are empty when Claude cited a ref that was not in its evidence pack."""

    type: str = Field(min_length=1, max_length=40)
    record: str | None = Field(default=None, max_length=40)
    id: str | None = Field(default=None, max_length=80)
    label: str = Field(min_length=1, max_length=300)


class ProposedTask(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    owner_id: UUID
    due_on: date
    definition_of_done: str | None = Field(default=None, max_length=2000)
    effort_size: Effort | None = None


class Metric(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    unit: str | None = Field(default=None, max_length=40)
    baseline: float = 0
    target: float


class NewObjective(BaseModel):
    title: str = Field(min_length=3, max_length=200)


class StrategyProposal(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category: Category
    objective_id: UUID | None = None
    new_objective: NewObjective | None = None
    justification: str = Field(min_length=3, max_length=2000)
    evidence: list[Evidence] = Field(default_factory=list, max_length=30)
    benefit: Money = Field(default_factory=Money)
    cost: Cost = Field(default_factory=Cost)
    risks: list[Risk] = Field(default_factory=list, max_length=3)
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    challenges: list[Challenge] = Field(default_factory=list, max_length=5)
    lead_id: UUID
    contributor_ids: list[UUID] = Field(default_factory=list, max_length=9)
    tasks: list[ProposedTask] = Field(default_factory=list, max_length=8)
    starts_on: date
    review_on: date
    ends_on: date
    metrics: list[Metric] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _rules(self) -> "StrategyProposal":
        if (self.objective_id is None) == (self.new_objective is None):
            raise ValueError("Link an existing objective or propose one new objective")
        if not (self.starts_on <= self.review_on and self.starts_on <= self.ends_on):
            raise ValueError("Review and end dates must be on or after the start date")
        self.contributor_ids = [c for c in dict.fromkeys(self.contributor_ids) if c != self.lead_id]
        return self


class InitiativeTask(BaseModel):
    id: UUID
    number: int
    title: str
    owner_name: str | None
    state: str
    due_on: date | None
    overdue: bool


class InitiativeMetric(BaseModel):
    id: UUID
    title: str
    unit: str | None
    start_value: float
    current_value: float | None
    target_value: float | None
    status: str


class Initiative(BaseModel):
    id: UUID
    number: int
    title: str
    category: str
    objective_id: UUID
    objective_title: str
    lead_id: UUID
    lead_name: str
    contributor_ids: list[UUID]
    contributor_names: list[str]
    justification: str
    benefit_amount: Decimal | None
    benefit_currency: str | None
    benefit_basis: str | None
    cost_amount: Decimal | None
    cost_currency: str | None
    cost_staff_days: Decimal | None
    cost_basis: str | None
    starts_on: date
    review_on: date
    ends_on: date
    status: str
    health: str
    outcome_note: str | None
    open_tasks: int
    overdue_tasks: int
    created_at: datetime
    # Founder only; empty for the lead and contributors.
    risks: list[dict[str, str]] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    challenges: list[dict[str, str]] = Field(default_factory=list)
    evidence: list[dict[str, str | None]] = Field(default_factory=list)
    decision_id: UUID | None = None
    source_draft_id: UUID | None = None
    actual_benefit_amount: Decimal | None = None
    actual_benefit_currency: str | None = None
    actual_benefit_evidence: str | None = None
    imperium_share: str | None = None


class InitiativeReview(BaseModel):
    day: date
    health: str
    reasons: list[str]
    summary: str | None
    advice: str | None
    assumptions: list[dict[str, str]]
    sources: list[dict[str, Any]]


class InitiativeDetail(Initiative):
    tasks: list[InitiativeTask]
    metrics: list[InitiativeMetric]
    # Founder only: the last weekly reviews, newest first.
    reviews: list[InitiativeReview] = Field(default_factory=list)


class StatusBody(BaseModel):
    action: Literal["pause", "resume", "stop", "succeed", "fail"]
    note: str | None = Field(default=None, max_length=4000)
    # Asked when closing.
    actual_benefit_amount: Decimal | None = Field(default=None, max_digits=16, decimal_places=2)
    actual_benefit_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    actual_benefit_evidence: str | None = Field(default=None, max_length=2000)
    imperium_share: Literal["none", "partly", "mainly"] | None = None
