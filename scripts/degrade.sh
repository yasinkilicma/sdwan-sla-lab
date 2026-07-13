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
