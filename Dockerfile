FROM alpine:latest

RUN apk add --no-cache python3 iproute2 iputils

COPY sla_policy.py controller.py /app/
COPY scripts/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /app

ENTRYPOINT ["/entrypoint.sh"]
