"""The words of every automatic email. Staff hear from "your Digital CEO", which is
Imperium (Bimad, 2026-12-23), never from Bimad by name. Fixed templates filled in from the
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
