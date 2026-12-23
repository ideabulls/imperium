"""Questions Imperium adds to the next check-in when an email asking why went
unanswered: a late task whose delay form was not filled in, or a check-in that
was never sent. They exist only where such an email was sent."""

from datetime import date

import asyncpg

from app.modules.email.templates import day_name


async def ask_unanswered(conn: asyncpg.Connection, day: date) -> int:
    from app.modules.followups.router import create_followup

    n = 0
    for t in await conn.fetch(
        """select distinct t.id, t.number, t.title, t.owner_id
             from ops.email_messages m
             join core.notifications n on n.id = any(m.notification_ids)
             join work.escalations e on e.id = n.source_id
              and e.rule_key = 'task_overdue' and e.status = 'open'
             join work.tasks t on t.id = e.record_id and t.owner_id = n.recipient_id
             join core.users u on u.id = t.owner_id and u.status = 'active'
            where m.category = 'overdue_tasks' and m.status = 'sent'
              and (m.sent_at at time zone 'Africa/Lagos')::date < $1 and t.due_on < $1
              and t.state in ('assigned', 'acknowledged', 'in_progress', 'blocked')
              and not exists (select 1 from work.task_events x
                               where x.task_id = t.id and x.kind = 'delay'
                                 and x.created_at >= e.opened_at)
              and not exists (select 1 from work.followups f
                               where f.task_id = t.id and f.created_by is null
                                 and f.created_at >= e.opened_at)""",
        day,
    ):
        await create_followup(
            conn,
            t["owner_id"],
            f"Task #{t['number']} ({t['title'][:200]}) is late. What is the reason, where does it "
            "stand, what new date can you keep, and what help do you need?",
            None,
            task_id=t["id"],
        )
        n += 1
    for c in await conn.fetch(
        """select distinct c.user_id, c.day
             from ops.email_messages m
             join core.notifications n on n.id = any(m.notification_ids)
              and n.kind = 'checkin.reminder'
             join work.checkins c on c.id = n.record_id and c.status = 'missed'
             join core.users u on u.id = c.user_id and u.status = 'active'
            where m.category = 'missed_checkins' and m.status = 'sent'
              and c.day < $1 and c.day >= $1::date - 7""",
        day,
    ):
        q = f"You did not send your check-in on {day_name(c['day'])}. What happened?"
        if await conn.fetchval(
            "select 1 from work.followups where user_id = $1 and question = $2", c["user_id"], q
        ):
            continue
        await create_followup(conn, c["user_id"], q, None)
        n += 1
    return n
