import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sla_policy import (
    LinkMetrics,
    ControllerState,
    link_ok,
    decide,
    parse_ping_output,
    LATENCY_THRESHOLD_MS,
    LOSS_THRESHOLD_PCT,
    HYSTERESIS_GOOD_COUNT,
)


def test_link_ok_when_healthy():
    metrics = LinkMetrics(latency_ms=10.0, loss_pct=0.0)
    assert link_ok(metrics) is True


def test_link_ok_false_when_latency_too_high():
    metrics = LinkMetrics(latency_ms=LATENCY_THRESHOLD_MS + 1, loss_pct=0.0)
    assert link_ok(metrics) is False


def test_link_ok_false_when_loss_too_high():
    metrics = LinkMetrics(latency_ms=10.0, loss_pct=LOSS_THRESHOLD_PCT + 1)
    assert link_ok(metrics) is False


def test_link_ok_false_when_unreachable():
    metrics = LinkMetrics(latency_ms=None, loss_pct=100.0)
    assert link_ok(metrics) is False


def test_decide_stays_on_wan1_when_both_healthy():
    state = ControllerState(active_path="wan1")
    wan1 = LinkMetrics(latency_ms=10.0, loss_pct=0.0)
    wan2 = LinkMetrics(latency_ms=10.0, loss_pct=0.0)
    assert decide(state, wan1, wan2) == "wan1"


def test_decide_fails_over_when_wan1_degrades():
    state = ControllerState(active_path="wan1")
    wan1 = LinkMetrics(latency_ms=200.0, loss_pct=30.0)
    wan2 = LinkMetrics(latency_ms=10.0, loss_pct=0.0)
    assert decide(state, wan1, wan2) == "wan2"


def test_decide_stays_on_wan1_if_wan2_also_bad():
    state = ControllerState(active_path="wan1")
    wan1 = LinkMetrics(latency_ms=200.0, loss_pct=30.0)
    wan2 = LinkMetrics(latency_ms=None, loss_pct=100.0)
    assert decide(state, wan1, wan2) == "wan1"


def test_decide_requires_hysteresis_before_reverting():
    state = ControllerState(active_path="wan2")
    wan1_good = LinkMetrics(latency_ms=10.0, loss_pct=0.0)
    wan2_good = LinkMetrics(latency_ms=10.0, loss_pct=0.0)

    for _ in range(HYSTERESIS_GOOD_COUNT - 1):
        result = decide(state, wan1_good, wan2_good)
        assert result == "wan2"

    result = decide(state, wan1_good, wan2_good)
    assert result == "wan1"


def test_decide_resets_hysteresis_counter_on_relapse():
    state = ControllerState(active_path="wan2")
    wan1_good = LinkMetrics(latency_ms=10.0, loss_pct=0.0)
    wan1_bad = LinkMetrics(latency_ms=200.0, loss_pct=30.0)
    wan2_good = LinkMetrics(latency_ms=10.0, loss_pct=0.0)

    decide(state, wan1_good, wan2_good)
    decide(state, wan1_bad, wan2_good)
    assert state.good_streak_on_primary == 0


def test_parse_ping_output_zero_loss():
    output = """PING 10.81.0.20 (10.81.0.20) 56(84) bytes of data.
64 bytes from 10.81.0.20: icmp_seq=1 ttl=64 time=0.091 ms
64 bytes from 10.81.0.20: icmp_seq=2 ttl=64 time=0.088 ms
64 bytes from 10.81.0.20: icmp_seq=3 ttl=64 time=0.095 ms

--- 10.81.0.20 ping statistics ---
3 packets transmitted, 3 received, 0% packet loss, time 2003ms
rtt min/avg/max/mdev = 0.088/0.091/0.095/0.003 ms
"""
    metrics = parse_ping_output(output)
    assert metrics.loss_pct == 0.0
    assert metrics.latency_ms == 0.091


def test_parse_ping_output_full_loss():
    output = """PING 10.82.0.20 (10.82.0.20) 56(84) bytes of data.

--- 10.82.0.20 ping statistics ---
3 packets transmitted, 0 received, 100% packet loss, time 2044ms
"""
    metrics = parse_ping_output(output)
    assert metrics.loss_pct == 100.0
    assert metrics.latency_ms is None


def test_parse_ping_output_partial_loss():
    # Alpine's iputils-ping reports non-round loss ratios with decimals
    # (e.g. 1 of 3 packets received -> "66.6667% packet loss"), not "66%".
    output = """PING 10.81.0.20 (10.81.0.20) 56(84) bytes of data.
64 bytes from 10.81.0.20: icmp_seq=1 ttl=64 time=150.234 ms

--- 10.81.0.20 ping statistics ---
3 packets transmitted, 1 received, 66.6667% packet loss, time 2010ms
rtt min/avg/max/mdev = 150.234/150.234/150.234/0.000 ms
"""
    metrics = parse_ping_output(output)
    assert metrics.loss_pct == pytest.approx(66.6667)
    assert metrics.latency_ms == 150.234


def test_parse_ping_output_loss_pct_never_exceeds_100():
    # Regression test: a naive `(\d+)% packet loss` regex greedily matches
    # the digits after the decimal point in "66.6667%", yielding a bogus
    # loss_pct of 6667.0. Any parsed loss value must stay in [0, 100].
    output = """PING 10.81.0.20 (10.81.0.20) 56(84) bytes of data.
64 bytes from 10.81.0.20: icmp_seq=1 ttl=64 time=150.641 ms

--- 10.81.0.20 ping statistics ---
3 packets transmitted, 1 received, 66.6667% packet loss, time 2062ms
rtt min/avg/max/mdev = 150.641/150.641/150.641/0.000 ms
"""
    metrics = parse_ping_output(output)
    assert 0.0 <= metrics.loss_pct <= 100.0
