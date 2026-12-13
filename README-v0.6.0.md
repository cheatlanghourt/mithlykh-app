# Mithly v0.6.0 — Messenger + feed interaction update

Base: v0.5.0 generated release. DEV only. Preserve existing compose.yaml, compose.override.yaml, secrets, volumes, port 80 and tunnel. Back up DB and commit/tag the existing version before applying. Inspect changes if you have edited files locally.

## Deployment

```sh
cd /opt/mithly/mithlykh-app
git status --short
mkdir -p /opt/mithly/backups
chmod 700 /opt/mithly/backups
umask 077
docker exec mithly-db pg_dump -U mithly -d mithly -Fc > /opt/mithly/backups/mithly_v050_$(date +%Y%m%d_%H%M%S).dump
unzip -o /tmp/mithly-v0.6.0-messenger-update.zip 'backend/*' README-v0.6.0.md 'test-v*.py'
docker compose up -d --no-deps --build api
docker compose ps
```

Once API healthy, run each smoke test: `smoke_test.py`, `social_smoke_test.py`, `media_smoke_test.py`, `connections_smoke_test.py`, `chat_smoke_test.py` via `docker exec mithly-api python SCRIPT`. Stop if any fail. Schema migration creates direct_messages and index; does not remove existing data.

```sh
cp -p default.conf /opt/mithly/backups/default.conf.v050.bak
unzip -p /tmp/mithly-v0.6.0-messenger-update.zip default.conf > default.conf
docker exec mithly-web nginx -t && docker exec mithly-web nginx -s reload
# only proceed if previous command succeeds
unzip -o /tmp/mithly-v0.6.0-messenger-update.zip 'site/*'
curl -fsS http://localhost/api/health
```

Verify through HTTPS in two separate browser profiles. Accepted friends can message each other, see history, typing and conversation activity; unfriending removes access, re-friending restores retained history. Messages are stored server-side (not end-to-end encrypted). WebSocket checks session/friendship and sends updates roughly every 2 seconds, with periodic HTTP fallback if disconnected; 24 concurrent sockets maximum for DEV. No site-wide online status, read receipts, attachments, calls, message deletion, reply threads, or comment-specific reactions. Reaction summary is based on actual counts, top three distinct emoji; Like toggles, arrow opens common reaction picker, plus opens existing complete emoji library. Comments show avatar initials, timestamp and rounded bubbles. Browser preview uses mocked API, not live PostgreSQL/Redis/Cloudflare. Keep Cloudflare Access enabled. Test public WSS upgrade (101) in browser developer tools; verify Cloudflare WebSockets enabled if needed. 

Local verification: Python syntax, JS syntax, mock Chromium messenger, desktop/mobile reaction/comment, connections and media tests, media helper unit checks. Live API, PostgreSQL migrations, actual WebSocket and Nginx not executed here.

Rollback: restore old tracked files with Git after reviewing changes; preserve secrets; restore default.conf in place (cat backup > default.conf), rebuild only api, nginx -t and reload. Additive direct_messages table can remain. Do not restore an old DB dump over live data without planning for data loss.
