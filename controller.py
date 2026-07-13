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
