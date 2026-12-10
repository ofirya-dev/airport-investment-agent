#!/bin/sh
# Hash the access codes for Caddy (they are never written to disk), start the agent on loopback,
# then run Caddy in the foreground on port 8000.
set -eu
: "${APP_ACCESS_CODE:?APP_ACCESS_CODE is required}"
ACCESS_HASH=$(caddy hash-password --plaintext "$APP_ACCESS_CODE")
REVIEWER_HASH=$(caddy hash-password --plaintext "${REVIEWER_ACCESS_CODE:-$APP_ACCESS_CODE}")
export ACCESS_HASH REVIEWER_HASH
unset APP_ACCESS_CODE REVIEWER_ACCESS_CODE
/app/airport serve --port 8080 &
exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
