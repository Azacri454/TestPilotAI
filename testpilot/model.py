"""Configuration and business contracts shared by the UI and worker."""

import operator
import os
import re
from dataclasses import dataclass, field
from ipaddress import ip_address
from urllib.parse import urlsplit
from typing import Literal

import idna
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

OPERATORS = {"eq": operator.eq, "le": operator.le, "ge": operator.ge, "lt": operator.lt}
FAULTS = ("offline", "slow", "api_error", "timeout", "session_expiry")
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
TESTING_MODES = {"passive": "Passive Inspection", "interactive": "Safe Interactive Exploration",
                 "functional": "Functional Testing"}
SCAN_MODES = {
    "quick": {"label": "Quick Scan", "max_tests": 8, "max_requests": 120, "max_duration_s": 35,
              "parallel": 3, "render_ms": 350},
    "smart": {"label": "Smart Scan", "max_tests": 25, "max_requests": 500, "max_duration_s": 120,
              "parallel": 3, "render_ms": 850},
    "deep": {"label": "Deep Testing", "max_tests": 60, "max_requests": 1200, "max_duration_s": 300,
             "parallel": 4, "render_ms": 1600},
}


def origin(url: str) -> tuple[str, str, int]:
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in url):
        raise ValueError("Enter a website URL without spaces, control characters or backslashes.")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError("Check the website hostname and port.") from None
    host = parsed.hostname
    if parsed.scheme not in {"http", "https"} or not host:
        raise ValueError("Enter a website URL beginning with http:// or https://.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Remove the username or password from the website URL.")
    if port == 0 or parsed.netloc.endswith(":"):
        raise ValueError("Enter a port between 1 and 65535 or omit the port.")
    if "%" in host:
        raise ValueError("Use a hostname or IP address without percent encoding.")
    bracketed = parsed.netloc.startswith("[")
    if bracketed and not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", parsed.netloc):
        raise ValueError("Check the bracketed IPv6 address and port.")
    try:
        host = str(ip_address(host))
    except ValueError:
        if bracketed:
            raise ValueError("Enter a valid IPv6 address.") from None
        try:
            host = idna.encode(host, uts46=True).decode("ascii")
        except idna.IDNAError:
            raise ValueError("Enter a valid website hostname.") from None
        if re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", host.rstrip(".").rsplit(".", 1)[-1]):
            raise ValueError("Enter IPv4 addresses in dotted decimal notation.")
    return parsed.scheme, host, port or (443 if parsed.scheme == "https" else 80)


def website_url(value: str) -> str:
    """Normalize a pasted address once, without sending a discovery request."""
    value = value.strip()
    if value.startswith("//"):
        value = "https:" + value
    elif not value.lower().startswith(("https://", "http://")):
        if not value or value[0] in "/?#" or "://" in value.split("?", 1)[0]:
            raise ValueError("Enter a website domain or HTTP(S) URL.")
        value = "https://" + value
        _, host, _ = origin(value)
        if "." not in host and ":" not in host and host != "localhost":
            raise ValueError("Enter a complete domain, or use an explicit URL for a local host.")
    canonical = origin_url(value)
    parts = urlsplit(value)
    return canonical + (parts.path or "/") + ("?" + parts.query if parts.query else "") + (
        "#" + parts.fragment if parts.fragment else "")


def origin_url(url: str) -> str:
    scheme, host, port = origin(url)
    address = f"[{host}]" if ":" in host else host
    if port != (443 if scheme == "https" else 80):
        address = f"{address}:{port}"
    return f"{scheme}://{address}"


def staging_origin(value):
    entry = value.strip()
    canonical = origin_url(entry)
    if entry not in {canonical, canonical + "/"} or origin(entry)[1] in LOOPBACK:
        raise ValueError("Enter one external origin with a lowercase scheme and host, "
                         "an optional non-default port, and no path, credentials, query or wildcard.")
    return canonical


def staging_origins():
    """Deployment policy, never supplied by a page, planner or mission payload."""
    sites = set()
    for entry in os.getenv("TESTPILOT_STAGING_ORIGINS", "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            sites.add(staging_origin(entry))
        except ValueError:
            continue
    return frozenset(sites)


class Rule(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    path: str = Field(pattern=r"^/(?:[^/?#][^?#]*)?$")
    selector: str = Field(min_length=1, max_length=240)
    op: str
    expected: float = Field(allow_inf_nan=False)
    approved: bool = False

    @field_validator("op")
    @classmethod
    def valid_operator(cls, value):
        if value not in OPERATORS:
            raise ValueError("Choose eq, le, ge or lt.")
        return value


class FictionalField(BaseModel):
    selector: str = Field(min_length=1, max_length=160)
    sample: Literal["email", "password", "username"]


class Workflow(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    path: str = Field(pattern=r"^/(?:[^/?#\\][^?#\\]*)?$")
    button: str = Field(min_length=1, max_length=160)
    outcome: str = Field(min_length=1, max_length=160)
    expected_text: str = Field(min_length=1, max_length=160)
    required_field: str = Field(default="", max_length=160)
    follow_up: list[str] = Field(default_factory=list, max_length=5, examples=[["#review", "#finish"]])
    fictional_fields: list[FictionalField] = Field(default_factory=list, max_length=6)


class Config(BaseModel):
    url: str
    mission: str = Field(default="", max_length=2000)
    requirements: str = Field(default="", max_length=4000)
    authorized: bool = False
    allowed_origin: str = ""
    staging_approval: str = ""
    concurrent_approval: str = ""
    staging_revision: str = ""
    max_tests: int = Field(default=14, ge=1, le=120)
    max_requests: int = Field(default=500, ge=10, le=2000)
    requests_per_second: int = Field(default=18, ge=2, le=30)
    timeout_ms: int = Field(default=12000, ge=1000, le=15000)
    max_duration_s: int = Field(default=120, ge=1, le=1800)
    scan_mode: str = "smart"
    weights: tuple[float, float, float, float] = (0.4, 0.3, 0.2, 0.1)
    model: str = Field(default="", max_length=120)
    rules: list[Rule] = Field(default_factory=list, max_length=24)
    users: int = Field(default=2, ge=2, le=5)
    faults: list[str] = Field(default_factory=lambda: list(FAULTS), max_length=5)
    recording: bool = True
    testing_mode: str = "passive"
    functional: bool = False
    workflows: list[Workflow] = Field(default_factory=list, max_length=8)
    expected_paths: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("url", "mission", "requirements", mode="before")
    @classmethod
    def strip_input(cls, value):
        return value.strip() if isinstance(value, str) else value

    @property
    def isolated(self):
        return origin(self.url)[1] in {"127.0.0.1", "::1"}

    @property
    def restricted_interaction(self):
        return self.testing_mode in {"interactive", "functional"} and not self.isolated

    @property
    def staging(self):
        return (self.testing_mode == "functional" or bool(self.concurrent_approval)) and not self.isolated

    def require_staging_approval(self, grants=None):
        target = origin_url(self.url)
        revision = (grants.get(target) if grants is not None else
                    "environment" if target in staging_origins() else None)
        if self.concurrent_approval and (self.concurrent_approval != target or not revision
                                         or not revision.startswith("multi:")):
            raise ValueError("Multi-User requires administrator approval for concurrent reads on this staging origin.")
        if (not self.authorized or self.allowed_origin != target
                or self.staging_approval != (target if self.testing_mode == "functional" else "")
                or not revision or (self.staging_revision or "environment") != revision):
            raise ValueError("External Functional Testing requires an allowlisted staging origin and explicit "
                             "approval for that origin. Otherwise use an approved isolated loopback application.")
        if self.workflows or self.functional:
            raise ValueError("Custom workflows remain restricted to isolated loopback applications.")

    @model_validator(mode="after")
    def valid_scope(self, info: ValidationInfo):
        site = origin(self.url)
        if self.testing_mode == "interactive" and self.authorized and not self.allowed_origin:
            self.allowed_origin = origin_url(self.url)
        if self.authorized or self.allowed_origin or site[1] not in LOOPBACK:
            if not self.authorized or not self.allowed_origin or origin(self.allowed_origin) != site:
                raise ValueError("Confirm permission for the exact website origin before starting.")
        if self.testing_mode not in TESTING_MODES:
            raise ValueError("Choose a supported testing mode.")
        if self.testing_mode == "interactive" and not self.authorized:
            raise ValueError("Authorize read-only interactions for this origin before starting.")
        if self.staging:
            self.require_staging_approval((info.context or {}).get("staging_grants"))
        elif self.staging_approval or self.staging_revision or self.concurrent_approval:
            raise ValueError("Staging approval is only valid for external Functional Testing.")
        if self.testing_mode == "functional" and not self.authorized:
            raise ValueError("Functional Testing requires an explicitly approved isolated loopback application.")
        if self.functional and (not self.authorized or not self.isolated or not self.workflows):
            raise ValueError("Functional checks require an approved loopback origin and at least one workflow.")
        if any(not path.startswith("/") or path.startswith("//") or any(char in path for char in "?#\\")
               for path in self.expected_paths):
            raise ValueError("Expected outcomes must use exact paths such as /examples/intentional-error.")
        if self.scan_mode not in SCAN_MODES:
            raise ValueError("Choose Quick Scan, Smart Scan or Deep Testing.")
        if any(not 0 <= weight <= 1 for weight in self.weights) or abs(sum(self.weights) - 1) > 1e-6:
            raise ValueError("Enter four weights between zero and one that sum to one.")
        if any(fault not in FAULTS for fault in self.faults):
            raise ValueError("Unknown network condition.")
        return self


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    kind: str
    url: str
    risk: float
    steps: tuple[str, ...] = ()
    data: dict = field(default_factory=dict)
