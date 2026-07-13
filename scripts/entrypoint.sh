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
