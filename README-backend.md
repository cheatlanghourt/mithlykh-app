# Mithly v0.4.0 — private backend foundation

Extract into the existing repository after checking for path conflicts. The existing compose.yaml, Dockerfile, start.sh, site and Nginx config remain unchanged. Compose automatically merges compose.override.yaml. Use project mithly-web, port 80 unchanged.

Create .env.backend with a generated hex password BEFORE starting services. Never commit it. Keep the file unchanged while the PostgreSQL data volume exists; changing the env password alone does not change an existing database password.

Start: `docker compose -p mithly-web up -d --build db redis api` (does not select web).
Check: `docker compose -p mithly-web ps` and `docker compose -p mithly-web exec -T api python smoke_test.py` once api is healthy.
Stop only new services: `docker compose -p mithly-web stop api db redis`. Do not use down -v; database data lives in the named volume.

This is an internal DEV API; the existing website remains a local-storage demo. API port 8000 is not published, and Nginx is not changed. Redis holds private auth rate counters; they reset when Redis restarts. PostgreSQL uses the initialization account (superuser) for this dev-only foundation; separate least-privilege runtime role and managed migrations before production. No email/phone verification, password reset, browser session integration, or social endpoints yet. Use only fake data. Protect DEV using Cloudflare Access before exposing API. Dependencies are version ranges, not a lockfile. Container integration tests must be run on your RHEL server.
