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
