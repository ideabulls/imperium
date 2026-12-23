"""The words of every automatic email. Staff hear from "your Digital CEO", which is
Imperium (Bimad, 2026-12-23), never from Bimad. Fixed templates filled in from the
record: no Claude call happens here, or anywhere on the way to Zoho."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.modules.email import service
from app.modules.email.service import Item

LABEL = {"focus": "Focus", "task": "Task", "guidance": "Guidance", "question": "Question"}


@dataclass
class Mail:
    subject: str
    html: str


def day_name(d: date) -> str:
    return f"{d:%A} {d.day} {d:%B %Y}"


def daily(name: str, day: date, items: list[Item], added: bool) -> Mail:
    """`items` are exactly what Bimad released."""
    first = (
        f"Your Digital CEO has added to your Daily Instructions for {day_name(day)}. "
        "This is the full list."
        if added
        else f"Your Digital CEO has released your Daily Instructions for {day_name(day)}."
    )
    return Mail(
        f"{'Added to your' if added else 'Your'} Daily Instructions, {day_name(day)}",
        service.render(
            name,
            [first],
            "Read and confirm",
            f"/instructions?day={day.isoformat()}",
            items=items,
            after=["Please open Imperium and confirm that you have read them."],
        ),
    )


def special(name: str, subject: str, text: str, answer_path: str | None = None) -> Mail:
    return Mail(
        f"Special instruction: {subject}",
        service.render(
            name,
            ["Your Digital CEO has sent you this instruction:"],
            "Answer in Imperium" if answer_path else "Read and confirm",
            answer_path or "/instructions",
            items=[Item(subject, text)],
            after=[
                "Please open Imperium and answer there."
                if answer_path
                else "Please open Imperium and confirm that you have read it."
            ],
        ),
    )


# How each kind reads for one item and for several: subject, first line, button.
@dataclass
class Shape:
    one: str
    many: str
    intro: str
    button: str
    list_path: str


SHAPES = {
    "new_tasks": Shape(
        "New task: {}",
        "{} new tasks for you",
        "Your Digital CEO has given you this. Please acknowledge it, or push back if something "
        "is wrong.",
        "Open the task",
        "/tasks",
    ),
    "task_reminders": Shape(
        "Reminder: {}",
        "Reminder: {} tasks need you",
        "This needs your attention.",
        "Open the task",
        "/tasks",
    ),
    "overdue_tasks": Shape(
        "Overdue: {}",
        "{} of your tasks are overdue",
        "This is past its due date and not finished. Please give the reason, where it "
        "stands, a new date and any help you need. If it is finished, mark it done.",
        "Explain the delay",
        "/tasks",
    ),
    "escalations": Shape(
        "Escalation: {}",
        "{} escalations need you",
        "This has not been resolved in time, so it has been raised to you.",
        "Open in Imperium",
        "/escalations",
    ),
    "missed_checkins": Shape(
        "{}",
        "Your check-ins and logs need you",
        "Please complete this now, and say in Imperium what held you up.",
        "Open Imperium",
        "/today",
    ),
}


def listed(category: str, name: str, items: list[Item]) -> Mail:
    """One email for everything of a kind that is waiting for the person."""
    s = SHAPES[category]
    single = items[0] if len(items) == 1 else None
    return Mail(
        s.one.format(single.label) if single else s.many.format(len(items)),
        service.render(
            name,
            [s.intro],
            s.button if single else "Open Imperium",
            (single.path or s.list_path) if single else s.list_path,
            # With several, each one gets its own link.
            items=[Item(i.label, i.text, None if single else i.path) for i in items],
        ),
    )


def due(d: date | None) -> str:
    return f"Due {day_name(d)}." if d else "No due date."


def item(category: str, e: Any) -> Item:
    """One line of a listed email, from the event and its live record."""
    task = f"Task #{e['number']}: {e['task_title']}" if e["number"] else ""
    path = f"/tasks/{e['task_id']}" if e["task_id"] else None
    if category == "new_tasks":
        done = f"\nDone means: {e['definition_of_done']}" if e["definition_of_done"] else ""
        return Item(task, due(e["due_on"]) + done, path)
    if category == "overdue_tasks":
        return Item(task, due(e["due_on"]), f"{path}?answer=delay")
    if category == "escalations":
        who = f"Person: {e['subject_name']}." if e["rule_key"] != "area_unowned" else ""
        detail = due(e["due_on"]) if e["rule_key"] == "task_overdue" else e["detail"]
        text = "\n".join(x for x in (detail, who) if x)
        if e["rule_key"] == "area_unowned":
            path = "/responsibilities"
        return Item(f"L{e['level']}: {e['esc_title']}", text, path or "/escalations")
    if category == "missed_checkins":
        if e["kind"] == "checkin.reminder":
            return Item(
                "Your check-in is overdue",
                "It was due at 10:30. When you submit it, please say why it is late.",
                "/today",
            )
        logs = e["rule_key"] == "daily_log_missed"
        own = e["esc_title"].removeprefix(e["subject_name"] or "").strip()
        return Item(f"You {own}", "Please get back on track today.", "/logs" if logs else "/today")
    if e["rule_key"] == "task_blocked":
        return Item(
            task,
            f"Still marked as blocked: {e['detail'] or 'no reason given'}\n"
            "If it is cleared, mark it unblocked. If not, say who can help.",
            path,
        )
    if e["kind"] == "task.due_soon":
        return Item(
            task, f"{due(e['due_on'])} If it will be late, say so now.", f"{path}?answer=delay"
        )
    return Item(task, f"Not acknowledged yet. {due(e['due_on'])}", path)


FINDINGS = 5
# The order in which the findings are taken from each report.
ORDER = {
    "chairman_brief": ("risks", "blocked", "overdue", "missed", "wins"),
    "weekly_report": ("risks", "patterns", "objectives", "people", "wins"),
}


def line(i: dict[str, Any]) -> str:
    """One item of a report, with its person as the report's own page shows it."""
    person, text = i.get("person"), str(i["text"])
    out = f"{person}: {text}" if person and not text.startswith(person) else text
    return out if len(out) <= 300 else out[:299].rstrip() + "…"


def report(
    category: str,
    name: str,
    day: date,
    headline: str | None,
    sections: list[dict[str, Any]],
    decisions: list[str],
    waiting: int,
) -> Mail:
    """Headline, top five findings, required action and a link; the rest stays
    in Imperium. `day` is the week's Monday for the weekly report."""
    brief = category == "chairman_brief"
    by_key = {s["key"]: s for s in sections}
    found = [
        Item(by_key[k]["title"], line(i))
        for k in ORDER[category]
        if k in by_key
        for i in by_key[k]["items"]
    ][:FINDINGS]
    actions = [f"- {d}" for d in decisions[:FINDINGS]]
    if len(decisions) > FINDINGS:
        actions.append(f"- and {len(decisions) - FINDINGS} more in Imperium")
    if waiting:
        actions.append(f"- {waiting} draft{'s' if waiting != 1 else ''} to decide in the Queue")
    what = "Chairman Brief" if brief else "Weekly Executive Report"
    when = day_name(day) if brief else f"week of {day_name(day)}"
    return Mail(
        f"{what}, {when}",
        service.render(
            name,
            [
                f"Your Digital CEO has prepared your {what}, {when}.",
                headline or "It was written from the records, without a headline.",
            ],
            "Read the full brief" if brief else "Read the full report",
            f"/brief?day={day.isoformat()}" if brief else f"/report?week={day.isoformat()}",
            items=[
                *(found or [Item("Findings", "Nothing stands out.")]),
                Item("Required from you", "\n".join(actions) or "Nothing needs your decision."),
            ],
        ),
    )


def ideas(name: str, reminder: bool) -> Mail:
    ask = "one or two ideas to grow Afroshine this week"
    return Mail(
        f"{'Reminder: ' if reminder else ''}Your ideas to grow Afroshine this week",
        service.render(
            name,
            [
                f"Your Digital CEO is still waiting for {ask}."
                if reminder
                else f"Your Digital CEO asks you for {ask}.",
                "A new client, a new service, a better way of working, a cost to cut: "
                "small ideas are welcome too.",
            ],
            "Share an idea",
            "/context?kind=idea",
            items=[Item("For each idea, say", "What to do\nHow it brings growth\nThe first step")],
            after=["Every idea counts: Imperium uses them in its weekly strategy review."],
        ),
    )
