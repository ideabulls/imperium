"""What Claude returns for Sales Intelligence, and the plain helpers that
normalise names and websites for de-duplication."""

import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel

PRODUCTS = (
    "ERP",
    "Workforce Management",
    "Visitor Management",
    "Access Control and Security",
    "AI Management and BI",
    "Identity Verification (VERIQ)",
    "Custom Software and Integrations",
)
INDUSTRIES = (
    "Manufacturing",
    "Oil and Gas",
    "Power",
    "Logistics",
    "Warehousing",
    "Commercial Real Estate",
    "Healthcare",
    "Banking",
    "Large Enterprise",
    "Other",
)

Product = Literal[
    "ERP",
    "Workforce Management",
    "Visitor Management",
    "Access Control and Security",
    "AI Management and BI",
    "Identity Verification (VERIQ)",
    "Custom Software and Integrations",
]
Industry = Literal[
    "Manufacturing",
    "Oil and Gas",
    "Power",
    "Logistics",
    "Warehousing",
    "Commercial Real Estate",
    "Healthcare",
    "Banking",
    "Large Enterprise",
    "Other",
]


class Finding(BaseModel):
    claim: str
    kind: Literal["profile", "scale", "sites", "technology", "signal", "contact", "other"]
    signal_type: Literal["tender", "expansion", "technology", "regulatory", "none"]
    url: str
    source_title: str
    published_on: str  # YYYY-MM-DD, YYYY-MM, or "" when the page shows no date
    label: Literal["fact", "assumption", "unverified"]


class Need(BaseModel):
    need: str
    product: Product
    strength: Literal["strong", "possible"]
    evidence_urls: list[str]


class Contact(BaseModel):
    name: str  # "" for a company channel
    title: str
    channel: Literal["email", "phone", "address", "web_form", "none"]
    value: str
    source_url: str


class Research(BaseModel):
    company_name: str
    website: str
    industry: Industry
    industry_fit: Literal["target", "adjacent", "none"]
    location: str
    profile: str
    scale_band: Literal["large", "medium", "small", "unknown"]
    sites_band: Literal["many", "several", "single", "unknown"]
    findings: list[Finding]
    needs: list[Need]
    contacts: list[Contact]
    next_action: str
    unverified_notes: str


class Candidate(BaseModel):
    name: str
    website: str
    industry: Industry
    location: str
    why: str
    source_url: str


class Discovery(BaseModel):
    candidates: list[Candidate]


_SUFFIXES = {
    "plc",
    "ltd",
    "limited",
    "nigeria",
    "nig",
    "company",
    "co",
    "inc",
    "the",
    "llc",
    "rc",
}


def name_key(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split()
    kept = [w for w in words if w not in _SUFFIXES]
    return " ".join(kept or words)


def domain_of(url: str | None) -> str | None:
    if not url or not url.strip():
        return None
    u = url.strip()
    if "://" not in u:
        u = "http://" + u
    host = (urlparse(u).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else None


def valid_url(url: str | None) -> bool:
    if not url:
        return False
    p = urlparse(url.strip())
    return p.scheme in ("http", "https") and bool(p.netloc) and "." in p.netloc
