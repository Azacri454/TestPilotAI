"""Configuration and business contracts shared by the UI and worker."""

import operator
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

OPERATORS = {"eq": operator.eq, "le": operator.le, "ge": operator.ge, "lt": operator.lt}
FAULTS = ("offline", "slow", "api_error", "timeout", "session_expiry")
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter an absolute HTTP or HTTPS URL.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs must not contain credentials.")
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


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


class Config(BaseModel):
    url: str
    mission: str = Field(min_length=1, max_length=2000)
    requirements: str = Field(default="", max_length=4000)
    authorized: bool = False
    allowed_origin: str = ""
    max_tests: int = Field(default=14, ge=1, le=40)
    max_requests: int = Field(default=500, ge=10, le=2000)
    requests_per_second: int = Field(default=18, ge=2, le=30)
    timeout_ms: int = Field(default=5000, ge=1000, le=15000)
    weights: tuple[float, float, float, float] = (0.4, 0.3, 0.2, 0.1)
    model: str = Field(default="", max_length=120)
    rules: list[Rule] = Field(default_factory=list, max_length=24)
    users: int = Field(default=2, ge=2, le=5)
    faults: list[str] = Field(default_factory=lambda: list(FAULTS), max_length=5)
    recording: bool = True

    @model_validator(mode="after")
    def valid_scope(self):
        site = origin(self.url)
        if site[1] not in LOOPBACK:
            if not self.authorized or not self.allowed_origin or origin(self.allowed_origin) != site:
                raise ValueError("External testing requires authorization and a matching approved origin.")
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
