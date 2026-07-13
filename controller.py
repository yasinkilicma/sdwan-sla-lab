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
