"""Zoho Mail over HTTPS: sign-in (OAuth 2.0), the mailbox check and sending.
Knows nothing about Imperium's records. Failures come back as one of four
kinds, so the caller knows whether an email may be sent again."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

SCOPES = "ZohoMail.messages.CREATE,ZohoMail.accounts.READ"


@dataclass(frozen=True)
class Region:
    label: str
    accounts: str
    mail: str


# Zoho keeps each account in one region. Tokens and the client secret are only
# ever sent to these addresses, whatever a sign-in response claims.
REGIONS: dict[str, Region] = {
    "us": Region("United States (zoho.com)", "https://accounts.zoho.com", "https://mail.zoho.com"),
    "eu": Region("Europe (zoho.eu)", "https://accounts.zoho.eu", "https://mail.zoho.eu"),
    "in": Region("India (zoho.in)", "https://accounts.zoho.in", "https://mail.zoho.in"),
    "au": Region(
        "Australia (zoho.com.au)", "https://accounts.zoho.com.au", "https://mail.zoho.com.au"
    ),
    "jp": Region("Japan (zoho.jp)", "https://accounts.zoho.jp", "https://mail.zoho.jp"),
    "ca": Region(
        "Canada (zohocloud.ca)", "https://accounts.zohocloud.ca", "https://mail.zohocloud.ca"
    ),
    "sa": Region("Saudi Arabia (zoho.sa)", "https://accounts.zoho.sa", "https://mail.zoho.sa"),
    "cn": Region("China (zoho.com.cn)", "https://accounts.zoho.com.cn", "https://mail.zoho.com.cn"),
}


def region_of(accounts_server: str) -> str | None:
    base = accounts_server.rstrip("/").lower()
    return next((k for k, r in REGIONS.items() if r.accounts == base), None)


class ZohoError(Exception):
    """`kind` is one of:
    temporary    nothing was sent; trying again is safe
    unconfirmed  the email was handed over but Zoho never answered; it may have gone
    refused      Zoho will not accept this request as it is
    reconnect    the saved permission no longer works
    disconnected Zoho is not connected at all
    """

    def __init__(self, kind: str, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message[:500]
        self.status = status


@dataclass(frozen=True)
class Tokens:
    access: str
    expires_in: int
    refresh: str | None


def authorize_url(region: str, client_id: str, redirect_uri: str, state: str) -> str:
    q = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",  # without it Zoho leaves out the refresh token the second time
        "state": state,
    }
    return f"{REGIONS[region].accounts}/oauth/v2/auth?{urlencode(q)}"


# Tests replace this with a stand-in for Zoho.
transport: httpx.AsyncBaseTransport | None = None


async def _request(method: str, url: str, **kw: Any) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=20, transport=transport) as c:
            return await c.request(method, url, **kw)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
        raise ZohoError("temporary", f"Could not reach Zoho ({type(e).__name__})") from e
    except httpx.TransportError as e:
        raise ZohoError("unconfirmed", f"Zoho did not answer ({type(e).__name__})") from e


def _json(r: httpx.Response) -> dict[str, Any] | None:
    try:
        v = r.json()
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _reason(body: dict[str, Any] | None) -> str:
    """Zoho's own explanation, from the few fields it puts one in."""
    if not body:
        return ""
    status, data = body.get("status"), body.get("data")
    parts = [
        status.get("description") if isinstance(status, dict) else None,
        data.get("errorCode") if isinstance(data, dict) else None,
        data.get("moreInfo") if isinstance(data, dict) else None,
    ]
    return ": ".join(str(p) for p in parts if p)[:300]


async def _token(region: str, form: dict[str, str]) -> Tokens:
    try:
        r = await _request("POST", f"{REGIONS[region].accounts}/oauth/v2/token", data=form)
    except ZohoError as e:
        # No email is involved, so asking for a token again is always safe.
        raise ZohoError("temporary", e.message) from e
    body = _json(r)
    if body and body.get("access_token"):
        return Tokens(
            access=str(body["access_token"]),
            expires_in=int(body.get("expires_in") or 3600),
            refresh=str(body["refresh_token"]) if body.get("refresh_token") else None,
        )
    # Zoho reports most token problems with a 200 and an "error" field.
    error = str(body.get("error") or "") if body else ""
    if error in ("invalid_client", "invalid_client_secret"):
        raise ZohoError(
            "refused",
            "Zoho did not accept the Client ID or Client Secret. Check both values in Render "
            "and that the region is right.",
            r.status_code,
        )
    if error in ("invalid_code", "invalid_grant"):
        raise ZohoError("reconnect", "Zoho no longer accepts the saved permission", r.status_code)
    if error == "redirect_uri_mismatch":
        raise ZohoError(
            "refused", "The return address in the Zoho application is different", r.status_code
        )
    # Includes "Access Denied", which is how Zoho limits token requests.
    raise ZohoError(
        "temporary", f"Zoho did not give a token ({error[:100] or r.status_code})", r.status_code
    )


async def exchange_code(
    region: str, client_id: str, client_secret: str, redirect_uri: str, code: str
) -> Tokens:
    return await _token(
        region,
        {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "code": code,
        },
    )


async def refresh(region: str, client_id: str, client_secret: str, refresh_token: str) -> Tokens:
    return await _token(
        region,
        {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
        },
    )


async def revoke(region: str, refresh_token: str) -> bool:
    try:
        r = await _request(
            "POST",
            f"{REGIONS[region].accounts}/oauth/v2/token/revoke",
            params={"token": refresh_token},
        )
    except ZohoError:
        return False
    body = _json(r)
    return r.is_success and not (body and body.get("error"))


async def find_mailbox(region: str, access: str, address: str) -> str | None:
    """The account number of the mailbox whose main address is `address`. An
    alias on somebody else's mailbox does not count."""
    r = await _request(
        "GET",
        f"{REGIONS[region].mail}/api/accounts",
        headers={"authorization": f"Zoho-oauthtoken {access}", "accept": "application/json"},
    )
    body = _json(r)
    if not r.is_success or body is None or not isinstance(body.get("data"), list):
        raise ZohoError(
            "refused",
            f"Zoho did not show the mailbox ({_reason(body) or r.status_code})",
            r.status_code,
        )
    for a in body["data"]:
        if not isinstance(a, dict) or a.get("type", "ZOHO_ACCOUNT") != "ZOHO_ACCOUNT":
            continue
        main = str(a.get("primaryEmailAddress") or a.get("mailboxAddress") or "")
        if main.lower() == address.lower() and a.get("accountId"):
            return str(a["accountId"])
    return None


async def send(
    region: str, account_id: str, access: str, sender: str, to: str, subject: str, html: str
) -> str | None:
    """Hand one email to Zoho. Returns Zoho's message number when it gives one."""
    r = await _request(
        "POST",
        f"{REGIONS[region].mail}/api/accounts/{account_id}/messages",
        headers={"authorization": f"Zoho-oauthtoken {access}", "accept": "application/json"},
        json={
            "fromAddress": sender,
            "toAddress": to,
            "subject": subject,
            "content": html,
            "mailFormat": "html",
        },
    )
    body = _json(r)
    status = body.get("status") if body else None
    code = status.get("code") if isinstance(status, dict) else None
    if r.is_success and body is not None and code in (None, 200, 201):
        data = body.get("data")
        mid = data.get("messageId") if isinstance(data, dict) else None
        return str(mid) if mid else None
    reason = _reason(body)
    if r.status_code == 401:
        raise ZohoError("reconnect", reason or "Zoho refused the permission", 401)
    if r.status_code == 429:
        raise ZohoError("temporary", reason or "Zoho's sending limit was reached", 429)
    if r.status_code >= 500 and body is not None:
        raise ZohoError("temporary", reason or "Zoho had an internal error", r.status_code)
    if r.status_code >= 500 or r.is_success:
        # A gateway error or an answer we can't read: the email may have gone.
        raise ZohoError("unconfirmed", "Zoho's answer could not be read", r.status_code)
    raise ZohoError("refused", reason or f"Zoho refused it ({r.status_code})", r.status_code)
