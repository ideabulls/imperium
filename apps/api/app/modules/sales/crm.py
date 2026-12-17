"""Operaplex CRM Database Pool, written as the virtual user JoyV.

Imperium calls only sign-in and the bulk insert (the add-one call is the
only other one it may use). JoyV's session could do more (edit or delete pool records, read
deals); this client never does. The password comes from the environment and
the session cookie is kept in memory only, never logged or stored."""

from typing import Any

import httpx
import structlog

from app.core.config import get_settings

log = structlog.get_logger()

LOGIN = "/api/auth/login"
BULK = "/api/dbrecords/bulk"
ONE = "/api/dbrecords"
BATCH_SIZE = 200

_cookie: dict[str, str] = {}


class CrmError(Exception):
    pass


def configured() -> bool:
    return bool(get_settings().operaplex_joyv_password)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=get_settings().operaplex_base_url, timeout=30)


async def _login(c: httpx.AsyncClient) -> None:
    s = get_settings()
    if not s.operaplex_joyv_password:
        raise CrmError("JoyV's password is not set (OPERAPLEX_JOYV_PASSWORD on Render)")
    r = await c.post(
        LOGIN, json={"username": s.operaplex_joyv_username, "password": s.operaplex_joyv_password}
    )
    if r.status_code == 401:
        raise CrmError("Operaplex refused JoyV's username or password")
    if r.status_code == 429:
        mins = (r.json() or {}).get("lockedMinutes", "some")
        raise CrmError(f"JoyV is locked out for {mins} minutes after failed sign-ins")
    if r.status_code != 200:
        raise CrmError(f"Operaplex sign-in failed ({r.status_code})")
    sid = r.cookies.get("connect.sid")
    if not sid:
        raise CrmError("Operaplex sign-in returned no session")
    _cookie["connect.sid"] = sid


async def check_login() -> None:
    async with _client() as c:
        await _login(c)


async def _post(c: httpx.AsyncClient, path: str, body: dict[str, Any]) -> httpx.Response:
    if not _cookie:
        await _login(c)
    r = await c.post(path, json=body, cookies=_cookie)
    if r.status_code == 401:
        _cookie.clear()
        await _login(c)
        r = await c.post(path, json=body, cookies=_cookie)
    return r


async def bulk_insert(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Insert in batches of up to 200. Returns summed counts and duplicate names."""
    total: dict[str, Any] = {
        "inserted": 0,
        "skipped": 0,
        "duplicates": 0,
        "researchAdded": 0,
        "duplicateNames": [],
        "errors": [],
    }
    async with _client() as c:
        for i in range(0, len(records), BATCH_SIZE):
            r = await _post(c, BULK, {"records": records[i : i + BATCH_SIZE]})
            if r.status_code != 200:
                raise CrmError(f"Operaplex bulk insert failed ({r.status_code})")
            body = r.json()
            if not body.get("ok"):
                raise CrmError("Operaplex bulk insert did not succeed")
            for k in ("inserted", "skipped", "duplicates", "researchAdded"):
                total[k] += int(body.get(k) or 0)
            total["duplicateNames"] += list(body.get("duplicateNames") or [])
            batch = records[i : i + BATCH_SIZE]
            total["errors"] += [_error(e, batch) for e in body.get("errors") or []]
    log.info(
        "crm.bulk_insert",
        inserted=total["inserted"],
        duplicates=total["duplicates"],
        errors=len(total["errors"]),
    )
    return total


async def insert_each(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Insert records one at a time with the single-record call, which saves the
    imperiumResearch column (the bulk call drops it). No dedupe on Operaplex's side:
    Imperium only sends companies it has not already pushed or seen in the pool.
    Returns the same totals as bulk_insert."""
    total: dict[str, Any] = {
        "inserted": 0,
        "skipped": 0,
        "duplicates": 0,
        "researchAdded": 0,
        "duplicateNames": [],
        "errors": [],
    }
    async with _client() as c:
        for rec in records:
            r = await _post(c, ONE, rec)
            if r.status_code not in (200, 201):
                try:
                    body = r.json()
                    why = body.get("error") or body.get("message") or str(body)
                except ValueError:
                    why = r.text[:200]
                total["skipped"] += 1
                total["errors"].append(
                    {"name": rec.get("name"), "error": f"{r.status_code}: {why}"[:300]}
                )
                continue
            total["inserted"] += 1
            try:
                body = r.json()
            except ValueError:
                body = {}
            added = body.get("researchAdded") if isinstance(body, dict) else None
            if added is None:
                added = 1 if rec.get("imperiumResearch") else 0
            total["researchAdded"] += int(added)
    log.info("crm.insert_each", inserted=total["inserted"], errors=len(total["errors"]))
    return total


def _error(e: Any, batch: list[dict[str, Any]]) -> dict[str, str | None]:
    """One per-record error from Operaplex, as {name, error}. The name comes from the
    error itself, or from its record index in the batch; None when neither is given."""
    if not isinstance(e, dict):
        return {"name": None, "error": str(e)[:300]}
    rec = e.get("record")
    name = e.get("name") or (rec.get("name") if isinstance(rec, dict) else None)
    idx = e.get("index")
    if not name and isinstance(idx, int) and 0 <= idx < len(batch):
        name = batch[idx].get("name")
    msg = e.get("error") or e.get("message") or e.get("reason") or str(e)
    return {"name": str(name) if name else None, "error": str(msg)[:300]}
