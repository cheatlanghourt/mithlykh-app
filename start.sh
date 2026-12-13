#!/bin/bash
set -eu

: "${TUNNEL_TOKEN:?TUNNEL_TOKEN is required}"

nginx -t

nginx -g 'daemon off;' &
NGINX_PID=$!

cloudflared tunnel --no-autoupdate run &
TUNNEL_PID=$!

cleanup() {
    kill "$NGINX_PID" "$TUNNEL_PID" 2>/dev/null || true
    wait "$NGINX_PID" 2>/dev/null || true
    wait "$TUNNEL_PID" 2>/dev/null || true
}

trap cleanup EXIT
trap 'exit 143' TERM INT

wait -n "$NGINX_PID" "$TUNNEL_PID"
