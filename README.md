# Imperium

Afroshine's virtual executive layer: a daily management rhythm of check-ins,
the Chairman Brief, Daily Instructions, task follow-up and a Corporate Brain.
Internal use only.

| Part | Path | Stack | Hosting |
| --- | --- | --- | --- |
| Web app | `apps/web` | Next.js 15, TypeScript, Tailwind | Vercel |
| API service | `apps/api` | FastAPI, Python 3.12 | Render (`render.yaml`) |
| Database | `supabase/migrations` | Postgres SQL, applied in file order | Supabase |

## Rules that the code enforces

- Only the AI gateway (`apps/api/app/ai/gateway`) may call Claude; a lint rule fails the build otherwise.
- No AI output reaches an employee before Bimad approves it.
- Every write is audited in the same transaction; the audit log is append-only and hash-chained.
- Email goes only to active staff and Bimad, from one Zoho mailbox (`apps/api/app/modules/email`). Automatic emails carry text Bimad released or approved (Daily Instructions, special instructions) or a fixed template (`templates.py`: tasks, reminders, overdue tasks, escalations, missed check-ins, weekly ideas) or, for Bimad only, the finished Chairman Brief and weekly report. Claude words only repeated or level 3 problems, and those wait in the Queue. Every kind stays off until Bimad switches it on in Settings.
- Phone alerts (`apps/api/app/modules/notifications/push.py`) come only from the in-app notifications and carry a fixed text per kind, never a title, name or figure: others can read a lock screen. Staff alerts wait for working hours.
- Sign-in links and temporary passwords are never emailed; they are shown once to the founder.
- Founder records (`knowledge.records`) are read and added only by Bimad and people Bimad switches on in Settings; sensitive ones need a second switch and serve only Bimad's own questions.
- All times are West Africa Time (Africa/Lagos).

## Local development

```
make install
make dev-api      # http://localhost:8000/api/v1/health
make dev-web      # http://localhost:3000
make test         # migrations from empty + SQL tests + API tests (needs PGHOST etc.)
```

Copy `apps/api/.env.example` to `apps/api/.env` and `apps/web/.env.example` to
`apps/web/.env.local`. Never commit real values.

## Plan

The sprint plan and design documents live in the Imperium Claude project.
Migration labels (0001 to 0042) follow the database design and architecture v2.
