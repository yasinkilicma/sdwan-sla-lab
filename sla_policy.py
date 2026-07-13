"""Pure SLA decision logic for the SD-WAN lab controller.

No I/O here — probing and route changes live in controller.py so this
module can be unit tested without Docker or root privileges.
"""

import re
from dataclasses import dataclass

LATENCY_THRESHOLD_MS = 80.0
LOSS_THRESHOLD_PCT = 5.0
HYSTERESIS_GOOD_COUNT = 3


@dataclass
class LinkMetrics:
    latency_ms: float | None
    loss_pct: float


@dataclass
class ControllerState:
    active_path: str  # "wan1" or "wan2"
    good_streak_on_primary: int = 0


def link_ok(metrics: LinkMetrics) -> bool:
    if metrics.latency_ms is None:
        return False
    return (
        metrics.latency_ms <= LATENCY_THRESHOLD_MS
        and metrics.loss_pct <= LOSS_THRESHOLD_PCT
    )


def decide(state: ControllerState, wan1: LinkMetrics, wan2: LinkMetrics) -> str:
    if state.active_path == "wan1":
        state.good_streak_on_primary = 0
        if link_ok(wan1):
            return "wan1"
        return "wan2" if link_ok(wan2) else "wan1"

    # active_path == "wan2"
    if link_ok(wan1):
        state.good_streak_on_primary += 1
        if state.good_streak_on_primary >= HYSTERESIS_GOOD_COUNT:
            state.good_streak_on_primary = 0
            return "wan1"
        return "wan2"

    state.good_streak_on_primary = 0
    return "wan2"


_LOSS_RE = re.compile(r"([\d.]+)% packet loss")
_RTT_RE = re.compile(r"rtt min/avg/max/mdev = [\d.]+/([\d.]+)/")


def parse_ping_output(output: str) -> LinkMetrics:
    loss_match = _LOSS_RE.search(output)
    loss_pct = float(loss_match.group(1)) if loss_match else 100.0

    rtt_match = _RTT_RE.search(output)
    latency_ms = float(rtt_match.group(1)) if rtt_match else None

    return LinkMetrics(latency_ms=latency_ms, loss_pct=loss_pct)
