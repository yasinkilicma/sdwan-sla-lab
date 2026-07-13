# SD-WAN SLA Path Selection Lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Docker-based lab where a controller continuously measures latency/loss over two simulated WAN links and automatically reroutes a single service route to the healthier link when an SLA threshold is violated.

**Architecture:** Two Alpine containers (`site-a` = controller/branch, `site-b` = responder/hub) connected over two isolated Docker networks (`wan1-net`, `wan2-net`). `site-a` runs a Python controller that pings `site-b` over both networks, decides the active path with a pure/testable policy function, and switches a single host route (`10.100.0.1/32`, bound to `site-b`'s loopback) between the two next-hops. `scripts/degrade.sh` injects `tc netem` latency/loss on demand to trigger failover live.

**Tech Stack:** Docker + Docker Compose, Alpine Linux, Python 3 (stdlib only — `subprocess`, `dataclasses`, no third-party runtime deps), `iproute2` (`ip`, `tc`), `iputils` (`ping`), `pytest` for unit tests (dev-only, local venv).

## Global Constraints

- Latency threshold: 80 ms (from spec `README.md` SLA-Parameter table) — hardcoded in `sla_policy.py` as `LATENCY_THRESHOLD_MS`.
- Packet loss threshold: 5 % — hardcoded as `LOSS_THRESHOLD_PCT`.
- Hysteresis: 3 consecutive good measurements on the primary link before reverting from WAN-2 back to WAN-1 — `HYSTERESIS_GOOD_COUNT`.
- Probe interval: 1 s.
- No BGP, no ADVPN, no web UI — out of scope per spec's "Nicht im Scope" section.
- Container naming/addressing must stay consistent with the existing `ipsec-vpn-ikev2` project's conventions (env-var-driven single Dockerfile, `cap_add: NET_ADMIN, NET_RAW`, `ipv4_address` static IPs, `apk add --no-cache` for packages).
- No `dev <iface>` hardcoding for `ip route` or `ping` — the kernel resolves the outgoing interface from the connected-subnet route to the gateway IP automatically, so we never assume `eth0`/`eth1` ordering.

---

### Task 1: SLA decision policy (pure, unit-tested)

**Files:**
- Create: `sla_policy.py`
- Test: `tests/test_sla_policy.py`
- Create: `requirements-dev.txt`

**Interfaces:**
- Produces: `LinkMetrics(latency_ms: float | None, loss_pct: float)` dataclass
- Produces: `link_ok(metrics: LinkMetrics) -> bool`
- Produces: `ControllerState(active_path: str, good_streak_on_primary: int = 0)` dataclass
- Produces: `decide(state: ControllerState, wan1: LinkMetrics, wan2: LinkMetrics) -> str` — returns `"wan1"` or `"wan2"`, mutates `state.good_streak_on_primary`
- Produces: `parse_ping_output(output: str) -> LinkMetrics` — parses `iputils ping` stdout
- Produces: `LATENCY_THRESHOLD_MS`, `LOSS_THRESHOLD_PCT`, `HYSTERESIS_GOOD_COUNT` module constants

- [ ] **Step 1: Create a local dev venv and install pytest**

```bash
cd ~/projects/sdwan-sla-lab
python3 -m venv venv
./venv/bin/pip install pytest
```

- [ ] **Step 2: Write `requirements-dev.txt`**

```
pytest>=8.0
```

- [ ] **Step 3: Write the failing tests**

Create `tests/test_sla_policy.py`:

```python
import sys
from pathlib import Path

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
    output = """PING 10.81.0.20 (10.81.0.20) 56(84) bytes of data.
64 bytes from 10.81.0.20: icmp_seq=1 ttl=64 time=150.234 ms

--- 10.81.0.20 ping statistics ---
3 packets transmitted, 1 received, 66% packet loss, time 2010ms
rtt min/avg/max/mdev = 150.234/150.234/150.234/0.000 ms
"""
    metrics = parse_ping_output(output)
    assert metrics.loss_pct == 66.0
    assert metrics.latency_ms == 150.234
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `./venv/bin/pytest tests/test_sla_policy.py -v`
Expected: `ModuleNotFoundError: No module named 'sla_policy'` (file doesn't exist yet)

- [ ] **Step 5: Write `sla_policy.py`**

```python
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


_LOSS_RE = re.compile(r"(\d+)% packet loss")
_RTT_RE = re.compile(r"rtt min/avg/max/mdev = [\d.]+/([\d.]+)/")


def parse_ping_output(output: str) -> LinkMetrics:
    loss_match = _LOSS_RE.search(output)
    loss_pct = float(loss_match.group(1)) if loss_match else 100.0

    rtt_match = _RTT_RE.search(output)
    latency_ms = float(rtt_match.group(1)) if rtt_match else None

    return LinkMetrics(latency_ms=latency_ms, loss_pct=loss_pct)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `./venv/bin/pytest tests/test_sla_policy.py -v`
Expected: `12 passed`

- [ ] **Step 7: Commit**

```bash
git add sla_policy.py tests/test_sla_policy.py requirements-dev.txt .gitignore
git commit -m "feat: add pure SLA decision policy with unit tests"
```

---

### Task 2: Docker Compose skeleton + baseline connectivity

**Files:**
- Create: `Dockerfile`
- Create: `docker-compose.yml`
- Create: `scripts/entrypoint.sh`

**Interfaces:**
- Consumes: nothing from Task 1 (this task is infra-only)
- Produces: two running containers (`sdwan-sla-lab-site-a-1`, `sdwan-sla-lab-site-b-1`) reachable from each other over `10.81.0.0/24` and `10.82.0.0/24`; `site-b` has `10.100.0.1/32` bound to `lo`

- [ ] **Step 1: Write `Dockerfile`**

```dockerfile
FROM alpine:latest

RUN apk add --no-cache python3 iproute2 iputils

COPY scripts/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /app

ENTRYPOINT ["/entrypoint.sh"]
```

- [ ] **Step 2: Write `scripts/entrypoint.sh` (baseline: bring the responder up, leave controller as a shell for now)**

```sh
#!/bin/sh
set -e

if [ "$ROLE" = "responder" ]; then
    ip addr add "$SERVICE_IP" dev lo 2>/dev/null || true
    ip link set lo up
    echo "responder ready: $SERVICE_IP bound to lo"
    exec tail -f /dev/null
fi

echo "controller placeholder: sleeping (Task 3 adds routing, Task 5 adds controller.py)"
exec tail -f /dev/null
```

- [ ] **Step 3: Write `docker-compose.yml`**

```yaml
networks:
  wan1-net:
    driver: bridge
    ipam:
      config:
        - subnet: 10.81.0.0/24
  wan2-net:
    driver: bridge
    ipam:
      config:
        - subnet: 10.82.0.0/24

services:
  site-a:
    build: .
    cap_add:
      - NET_ADMIN
      - NET_RAW
    environment:
      - ROLE=controller
      - SERVICE_IP=10.100.0.1/32
      - WAN1_GW=10.81.0.20
      - WAN2_GW=10.82.0.20
    networks:
      wan1-net:
        ipv4_address: 10.81.0.10
      wan2-net:
        ipv4_address: 10.82.0.10

  site-b:
    build: .
    cap_add:
      - NET_ADMIN
      - NET_RAW
    environment:
      - ROLE=responder
      - SERVICE_IP=10.100.0.1/32
    networks:
      wan1-net:
        ipv4_address: 10.81.0.20
      wan2-net:
        ipv4_address: 10.82.0.20
```

- [ ] **Step 4: Build and start, verify baseline connectivity**

Run:
```bash
chmod +x scripts/entrypoint.sh
docker compose build
docker compose up -d
docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.81.0.20
docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.82.0.20
docker exec sdwan-sla-lab-site-b-1 ip addr show lo
```
Expected: both `ping` commands show `0% packet loss`; `ip addr show lo` lists `10.100.0.1/32`.

- [ ] **Step 5: Commit**

```bash
git add Dockerfile docker-compose.yml scripts/entrypoint.sh
git commit -m "feat: docker-compose skeleton with two WAN networks and baseline connectivity"
```

---

### Task 3: Initial routing (WAN-1 default path)

**Files:**
- Modify: `scripts/entrypoint.sh`

**Interfaces:**
- Consumes: `SERVICE_IP`, `WAN1_GW` env vars from Task 2's `docker-compose.yml`
- Produces: `site-a` has a route `10.100.0.1/32 via 10.81.0.20` at boot

- [ ] **Step 1: Update entrypoint to install the initial WAN-1 route for the controller role**

Replace the controller placeholder branch in `scripts/entrypoint.sh`:

```sh
#!/bin/sh
set -e

if [ "$ROLE" = "responder" ]; then
    ip addr add "$SERVICE_IP" dev lo 2>/dev/null || true
    ip link set lo up
    echo "responder ready: $SERVICE_IP bound to lo"
    exec tail -f /dev/null
fi

# ROLE=controller: start on WAN-1
ip route replace "$SERVICE_IP" via "$WAN1_GW"
echo "initial route: $SERVICE_IP via $WAN1_GW (wan1)"
exec tail -f /dev/null
```

- [ ] **Step 2: Rebuild, restart, and verify the route + end-to-end reachability**

Run:
```bash
docker compose up -d --build
docker exec sdwan-sla-lab-site-a-1 ip route show 10.100.0.1
docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.100.0.1
```
Expected: `ip route show` prints `10.100.0.1 via 10.81.0.20`; `ping` shows `0% packet loss`.

- [ ] **Step 3: Commit**

```bash
git add scripts/entrypoint.sh
git commit -m "feat: install initial WAN-1 service route on controller boot"
```

---

### Task 4: Probing wired to real ping (manual verification, no route switching yet)

**Files:**
- Create: `controller.py`
- Modify: `docker-compose.yml` (mount `controller.py` and `sla_policy.py` into the image build context — no change needed if `Dockerfile` COPYs them; see Step 1)
- Modify: `Dockerfile`

**Interfaces:**
- Consumes: `sla_policy.LinkMetrics`, `sla_policy.parse_ping_output` from Task 1
- Produces: `run_ping(target_ip: str) -> LinkMetrics` — impure, shells out to `ping`
- Produces: a running `probe_loop()` that prints `wan1=<LinkMetrics> wan2=<LinkMetrics>` once per second (no route switching in this task)

- [ ] **Step 1: Add `controller.py` and `sla_policy.py` to the image in `Dockerfile`**

```dockerfile
FROM alpine:latest

RUN apk add --no-cache python3 iproute2 iputils

COPY sla_policy.py controller.py /app/
COPY scripts/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /app

ENTRYPOINT ["/entrypoint.sh"]
```

- [ ] **Step 2: Write `controller.py` (probing only for this task)**

```python
"""SD-WAN SLA controller: probes both WAN links and prints live metrics.

Route switching is added in Task 5.
"""

import os
import subprocess
import time

from sla_policy import LinkMetrics, parse_ping_output

WAN1_GW = os.environ["WAN1_GW"]
WAN2_GW = os.environ["WAN2_GW"]
PROBE_INTERVAL_SECONDS = 1
PING_COUNT = 3
PING_TIMEOUT_SECONDS = 1


def run_ping(target_ip: str) -> LinkMetrics:
    result = subprocess.run(
        ["ping", "-c", str(PING_COUNT), "-W", str(PING_TIMEOUT_SECONDS), target_ip],
        capture_output=True,
        text=True,
    )
    return parse_ping_output(result.stdout)


def probe_loop() -> None:
    while True:
        wan1 = run_ping(WAN1_GW)
        wan2 = run_ping(WAN2_GW)
        print(f"wan1={wan1} wan2={wan2}", flush=True)
        time.sleep(PROBE_INTERVAL_SECONDS)


if __name__ == "__main__":
    probe_loop()
```

- [ ] **Step 3: Point the controller entrypoint at the script**

Replace the last line of the controller branch in `scripts/entrypoint.sh` (keep the route-install lines from Task 3):

```sh
#!/bin/sh
set -e

if [ "$ROLE" = "responder" ]; then
    ip addr add "$SERVICE_IP" dev lo 2>/dev/null || true
    ip link set lo up
    echo "responder ready: $SERVICE_IP bound to lo"
    exec tail -f /dev/null
fi

# ROLE=controller: start on WAN-1
ip route replace "$SERVICE_IP" via "$WAN1_GW"
echo "initial route: $SERVICE_IP via $WAN1_GW (wan1)"
exec python3 /app/controller.py
```

- [ ] **Step 4: Rebuild and observe live output**

Run:
```bash
docker compose up -d --build
docker logs -f sdwan-sla-lab-site-a-1
```
Expected: one `wan1=LinkMetrics(...) wan2=LinkMetrics(...)` line per second, both showing `loss_pct=0.0` and small `latency_ms`. Stop watching with `Ctrl+C` (container keeps running).

- [ ] **Step 5: Commit**

```bash
git add Dockerfile controller.py scripts/entrypoint.sh
git commit -m "feat: wire live ping probing into controller loop"
```

---

### Task 5: Route switching wired into the controller

**Files:**
- Modify: `controller.py`

**Interfaces:**
- Consumes: `sla_policy.ControllerState`, `sla_policy.decide` from Task 1
- Produces: `apply_route(path: str) -> None` — impure, runs `ip route replace`
- Produces: timestamped stdout log line on every path switch (used in Task 6 to measure failover time)

- [ ] **Step 1: Extend `controller.py` with decision + route-switching**

```python
"""SD-WAN SLA controller: probes both WAN links, decides the active path,
and switches the service route when the decision changes.
"""

import datetime
import os
import subprocess
import time

from sla_policy import ControllerState, LinkMetrics, decide, parse_ping_output

WAN1_GW = os.environ["WAN1_GW"]
WAN2_GW = os.environ["WAN2_GW"]
SERVICE_IP = os.environ["SERVICE_IP"]
PROBE_INTERVAL_SECONDS = 1
PING_COUNT = 3
PING_TIMEOUT_SECONDS = 1

_GATEWAY_FOR_PATH = {"wan1": WAN1_GW, "wan2": WAN2_GW}


def run_ping(target_ip: str) -> LinkMetrics:
    result = subprocess.run(
        ["ping", "-c", str(PING_COUNT), "-W", str(PING_TIMEOUT_SECONDS), target_ip],
        capture_output=True,
        text=True,
    )
    return parse_ping_output(result.stdout)


def apply_route(path: str) -> None:
    gateway = _GATEWAY_FOR_PATH[path]
    subprocess.run(
        ["ip", "route", "replace", SERVICE_IP, "via", gateway],
        check=True,
    )


def log(message: str) -> None:
    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    print(f"[{timestamp}] {message}", flush=True)


def probe_loop() -> None:
    state = ControllerState(active_path="wan1")
    log(f"controller started, active_path={state.active_path}")

    while True:
        wan1 = run_ping(WAN1_GW)
        wan2 = run_ping(WAN2_GW)
        new_path = decide(state, wan1, wan2)

        if new_path != state.active_path:
            log(
                f"SLA violation detected -> switching {state.active_path} -> {new_path} "
                f"(wan1={wan1} wan2={wan2})"
            )
            apply_route(new_path)
            state.active_path = new_path
        else:
            log(f"active_path={state.active_path} wan1={wan1} wan2={wan2}")

        time.sleep(PROBE_INTERVAL_SECONDS)


if __name__ == "__main__":
    probe_loop()
```

- [ ] **Step 2: Rebuild and verify steady-state behavior (no switching expected — both links healthy)**

Run:
```bash
docker compose up -d --build
docker logs -f sdwan-sla-lab-site-a-1
```
Expected: repeated `active_path=wan1 wan1=... wan2=...` lines, no `SLA violation` line. Stop watching with `Ctrl+C`.

- [ ] **Step 3: Commit**

```bash
git add controller.py
git commit -m "feat: switch service route automatically on SLA violation"
```

---

### Task 6: Live failover demo (`tc netem` degradation script)

**Files:**
- Create: `scripts/degrade.sh`
- Modify: `README.md` (fill in measured failover time under "Erfolgskriterien")

**Interfaces:**
- Consumes: running `sdwan-sla-lab-site-a-1` container from Task 5
- Produces: `scripts/degrade.sh on|off` — injects/removes `tc netem` on the container's WAN-1 interface, auto-detected by IP (no hardcoded `eth0`/`eth1`)

- [ ] **Step 1: Write `scripts/degrade.sh`**

```bash
#!/bin/bash
# Usage: ./scripts/degrade.sh on|off
set -euo pipefail

ACTION="${1:-}"
CONTAINER="sdwan-sla-lab-site-a-1"

if [ "$ACTION" != "on" ] && [ "$ACTION" != "off" ]; then
    echo "Usage: $0 on|off"
    exit 1
fi

IFACE=$(docker exec "$CONTAINER" sh -c \
    "ip -4 -o addr show | grep 10.81.0.10 | awk '{print \$2}'")

if [ -z "$IFACE" ]; then
    echo "Could not find WAN-1 interface on $CONTAINER" >&2
    exit 1
fi

if [ "$ACTION" = "on" ]; then
    docker exec "$CONTAINER" tc qdisc replace dev "$IFACE" root netem delay 150ms loss 20%
    echo "WAN-1 degraded on $IFACE (150ms delay, 20% loss)"
else
    docker exec "$CONTAINER" tc qdisc del dev "$IFACE" root netem 2>/dev/null || true
    echo "WAN-1 restored on $IFACE"
fi
```

- [ ] **Step 2: Run the end-to-end failover demo and record timing**

Run:
```bash
chmod +x scripts/degrade.sh
docker compose up -d --build
docker logs -f sdwan-sla-lab-site-a-1 &
LOG_PID=$!

sleep 5
date -u +"%Y-%m-%dT%H:%M:%SZ"   # note this as T0
./scripts/degrade.sh on

sleep 15                          # let a few bad probes + the switch happen

./scripts/degrade.sh off
sleep 10                          # let hysteresis complete the revert to wan1

kill $LOG_PID
```
Expected: in the log output, an `SLA violation detected -> switching wan1 -> wan2` line appears within a few seconds after `T0`, and a `switching wan2 -> wan1` line appears roughly `HYSTERESIS_GOOD_COUNT` seconds after `degrade.sh off`. Compute the failover time as the gap between `T0` and the `switching wan1 -> wan2` timestamp.

- [ ] **Step 3: Fill in the measured failover time in `README.md`**

In the "Erfolgskriterien" section, replace the placeholder bullet:

```
- README dokumentiert eine gemessene Failover-Zeit (z.B. "Erkennung + Umschaltung
  in < 3s") als konkrete, zitierbare Kennzahl fürs CV
```

with the actual measured value from Step 2, e.g.:

```
- Gemessene Failover-Zeit: Erkennung + Umschaltung von WAN-1 auf WAN-2 in <N> Sekunden
  (Log-Zeitstempel aus `docker logs sdwan-sla-lab-site-a-1`, siehe Schnellstart unten)
```

- [ ] **Step 4: Commit**

```bash
git add scripts/degrade.sh README.md
git commit -m "feat: add live WAN degradation script and record measured failover time"
```

---

### Task 7: README finalization (quick-start + verification sections)

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: nothing new — this task only documents the finished behavior from Tasks 1–6

- [ ] **Step 1: Add "Schnellstart" and "Verbindung testen" sections to `README.md`**, matching the sibling `ipsec-vpn-ikev2` project's structure. Insert after the "Projektstruktur" section:

```markdown
## Schnellstart

\`\`\`bash
cd sdwan-sla-lab
python3 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt
./venv/bin/pytest tests/ -v          # SLA-Policy-Unit-Tests, kein Docker nötig

docker compose build
docker compose up -d
\`\`\`

## Live-Failover-Demo

\`\`\`bash
docker logs -f sdwan-sla-lab-site-a-1   # in einem Terminal offen lassen

./scripts/degrade.sh on     # WAN-1 künstlich verschlechtern
# -> Log zeigt "SLA violation detected -> switching wan1 -> wan2"

./scripts/degrade.sh off    # WAN-1 wiederherstellen
# -> Log zeigt nach Hysterese-Fenster "switching wan2 -> wan1"
\`\`\`

## Verbindung testen

\`\`\`bash
docker exec sdwan-sla-lab-site-a-1 ip route show 10.100.0.1
docker exec sdwan-sla-lab-site-a-1 ping -c 4 10.100.0.1
\`\`\`
```

(Use literal triple backticks in the file — shown escaped above only because this plan step is itself inside a code block.)

- [ ] **Step 2: Proofread the full `README.md` for consistency with the implemented code** (env var names, IP addresses, container names all match `docker-compose.yml` and `controller.py`)

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add quick-start and live-demo instructions"
```
