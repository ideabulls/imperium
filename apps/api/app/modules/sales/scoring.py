"""Evidence checks and scoring. Pure functions: the model gathers evidence,
these rules decide what counts and what it is worth. Every point in a score
names the evidence that earned it."""

from datetime import date
from typing import Any

from app.modules.sales.models import Research, domain_of, valid_url

DEFAULT_WEIGHTS: dict[str, Any] = {
    "fit_share": 0.6,
    "fit": {"industry": 25, "scale": 20, "sites": 20, "products": 20, "reach": 15},
    "intent": {"tender": 35, "expansion": 25, "technology": 20, "regulatory": 10, "recency": 10},
    "bands": {"A": 75, "B": 60, "C": 45},
    "fresh_days": 90,
    "max_signal_days": 365,
}


def parse_day(s: str | None, today: date) -> date | None:
    """YYYY-MM-DD or YYYY-MM (first of month). A bare year or a future date is no date."""
    if not s:
        return None
    s = s.strip()
    try:
        if len(s) == 10:
            d = date.fromisoformat(s)
        elif len(s) == 7:
            d = date.fromisoformat(s + "-01")
        else:
            return None
    except ValueError:
        return None
    return None if d > today else d


def check(r: Research, today: date) -> dict[str, Any]:
    """Drop what has no source; keep the rest with its label. Never invents a contact."""
    findings: list[dict[str, Any]] = []
    dropped: list[str] = []
    for f in r.findings:
        if not valid_url(f.url):
            dropped.append(f"No usable source URL: {f.claim[:120]}")
            continue
        sig = None if f.signal_type == "none" else f.signal_type
        kind = f.kind
        if kind == "signal" and sig is None:
            kind = "other"
        findings.append(
            {
                "kind": kind,
                "signal_type": sig,
                "claim": f.claim.strip()[:2000],
                "url": f.url.strip(),
                "source_title": f.source_title.strip()[:300] or None,
                "published_on": parse_day(f.published_on, today),
                "label": f.label,
            }
        )
    urls = {f["url"] for f in findings}
    needs: list[dict[str, Any]] = []
    for n in r.needs:
        backed = [u for u in n.evidence_urls if u.strip() in urls]
        if not backed:
            dropped.append(f"Need without sourced evidence: {n.need[:120]}")
            continue
        needs.append(
            {"need": n.need.strip(), "product": n.product, "strength": n.strength, "urls": backed}
        )
    contacts: list[dict[str, Any]] = []
    for c in r.contacts:
        sourced = valid_url(c.source_url)
        value = c.value.strip() or None
        if c.channel == "email" and value and ("@" not in value or not sourced):
            # An email is only kept when a page shows it; never built from a name.
            dropped.append(f"Email without a source page: {c.name or 'company'}")
            value = None
        if not sourced and not c.name.strip():
            continue
        contacts.append(
            {
                "name": c.name.strip() or None,
                "title": c.title.strip() or None,
                "channel": c.channel if value else "none",
                "value": value,
                "source_url": c.source_url.strip() if sourced else None,
                "verification": "verified" if sourced else "unverified",
            }
        )
    return {"findings": findings, "needs": needs, "contacts": contacts, "dropped": dropped}


def score(
    company: dict[str, Any],
    evidence: list[dict[str, Any]],
    needs: list[dict[str, Any]],
    contacts: list[dict[str, Any]],
    today: date,
    weights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    wf, wi = w["fit"], w["intent"]
    detail: list[dict[str, Any]] = []
    flags: list[str] = []
    facts = [e for e in evidence if e["label"] == "fact"]

    def add(score_name: str, factor: str, pts: float, top: int, why: str) -> float:
        detail.append(
            {"score": score_name, "factor": factor, "points": round(pts), "max": top, "why": why}
        )
        return pts

    # Fit -------------------------------------------------------------------
    fit = 0.0
    ind = {"target": 1.0, "adjacent": 0.5}.get(str(company.get("industry_fit")), 0.0)
    fit += add(
        "fit",
        "Target industry",
        wf["industry"] * ind,
        wf["industry"],
        str(company.get("industry") or "unknown"),
    )
    sized = [e for e in facts if e["kind"] in ("scale", "sites")]
    if not sized:
        flags.append("Size not backed by a sourced fact")
    sb = {"large": 1.0, "medium": 0.6, "small": 0.25}.get(str(company.get("scale_band")), 0.0)
    fit += add(
        "fit",
        "Scale",
        wf["scale"] * sb if sized else 0,
        wf["scale"],
        f"{company.get('scale_band')}" + ("" if sized else " (unsourced, 0)"),
    )
    st = {"many": 1.0, "several": 0.6, "single": 0.25}.get(str(company.get("sites_band")), 0.0)
    fit += add(
        "fit",
        "Sites and people to manage",
        wf["sites"] * st if sized else 0,
        wf["sites"],
        f"{company.get('sites_band')}" + ("" if sized else " (unsourced, 0)"),
    )
    prod = sum(8 if n["strength"] == "strong" else 4 for n in needs)
    fit += add(
        "fit",
        "Product match",
        min(prod, wf["products"]),
        wf["products"],
        ", ".join(sorted({n["product"] for n in needs})) or "none evidenced",
    )
    named = [c for c in contacts if c["verification"] == "verified" and c.get("name")]
    channel = [c for c in contacts if c["verification"] == "verified" and c.get("value")]
    reach = 1.0 if named else 0.5 if channel else 0.0
    fit += add(
        "fit",
        "Reachability",
        wf["reach"] * reach,
        wf["reach"],
        "named decision-maker on a source page"
        if named
        else "company channel only"
        if channel
        else "no sourced contact",
    )

    # Intent ----------------------------------------------------------------
    intent = 0.0
    freshest: date | None = None
    for sig in ("tender", "expansion", "technology", "regulatory"):
        rows = [
            e
            for e in facts
            if e["signal_type"] == sig
            and e["published_on"] is not None
            and (today - e["published_on"]).days <= w["max_signal_days"]
        ]
        if not rows:
            continue
        best = max(rows, key=lambda e: e["published_on"])
        freshest = max(freshest, best["published_on"]) if freshest else best["published_on"]
        domains = {domain_of(e["url"]) for e in rows}
        if len(domains) < 2:
            flags.append(f"{sig.title()} signal has one source only")
        intent += add(
            "intent",
            sig.title(),
            wi[sig],
            wi[sig],
            f"{best['claim'][:140]} ({best['published_on']})",
        )
    age = (today - freshest).days if freshest else None
    rec = 1.0 if age is not None and age <= w["fresh_days"] else 0.5 if age and age <= 180 else 0
    intent += add(
        "intent",
        "Recency",
        wi["recency"] * rec,
        wi["recency"],
        f"freshest signal {age} days old" if age is not None else "no dated signal",
    )
    if freshest is None:
        flags.append("No sourced buying signal from the last year: a profile is not intent")

    fit_i, intent_i = round(min(fit, 100)), round(min(intent, 100))
    combined = round(w["fit_share"] * fit_i + (1 - w["fit_share"]) * intent_i)
    b = w["bands"]
    fresh = age is not None and age <= w["fresh_days"]
    if combined >= b["A"] and fresh:
        priority = "A"
    elif combined >= b["B"]:
        priority = "B"
        if combined >= b["A"]:
            flags.append("Score reaches A but no verified signal under 90 days")
    elif combined >= b["C"]:
        priority = "C"
    else:
        priority = "D"
    return {
        "fit": fit_i,
        "intent": intent_i,
        "combined": combined,
        "priority": priority,
        "detail": detail,
        "flags": flags,
    }
