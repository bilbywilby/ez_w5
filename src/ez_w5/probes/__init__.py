"""Probe protocol and registry. All hardware reads funnel through here."""
from __future__ import annotations

import dataclasses
import enum
import time
from typing import Protocol


class Severity(enum.Enum):
    OK = "ok"
    WARN = "warn"
    CRIT = "crit"
    UNKNOWN = "unknown"


@dataclasses.dataclass(frozen=True, slots=True)
class ProbeResult:
    name: str
    severity: Severity
    summary: str
    metrics: dict[str, float] = dataclasses.field(default_factory=dict)
    measured_at: float = dataclasses.field(default_factory=time.monotonic)


class Probe(Protocol):
    name: str
    def run(self) -> ProbeResult: ...


def safe(probe: Probe) -> ProbeResult:
    """Hardware weirdness degrades to UNKNOWN, never raises."""
    try:
        return probe.run()
    except Exception as exc:  # boundary layer: log-and-degrade is correct
        return ProbeResult(probe.name, Severity.UNKNOWN, f"probe failed: {exc}")
