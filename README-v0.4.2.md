# Mithly v0.4.2 — private DEV update

Based on Git archive commit `4a158d5ed69337252169a7b55000de45daa446a8`.
This is an overlay of changed source files, not a complete project. No credentials, database dumps, or `.git` contents are included. Keep your existing compose files, environment files, Cloudflare tunnel, port 80, PostgreSQL 16 and Redis alpine3.22 unchanged.

## Changes
- Root page now integrates registration, login, profile, and real latest feed; `/auth.html` redirects to root.
- Secure, HttpOnly, SameSite=Strict, host-only browser session cookie (12 hours); existing bearer API remains supported. Same-origin mutation checks and per-user write rate limits.
- PostgreSQL additive schema at startup: posts, comments, reactions, users.bio. Existing users/sessions are preserved. Authenticated members see public posts; private posts only their author. Owner-only post editing/deletion. Comment deletion by comment author or post author. Reactions one per account per post. Cursor pagination. No automatic import of old demo content.
- Existing blue branding, responsive shell and 3,578 emoji entries, animated emoji and Khmer stickers reused. Emoji preferences, theme and language only stored locally. Search filters loaded posts, not all database records. No live push; refresh feed to see other accounts' posts.
- Local-only demos (stories, messaging, friends, media, circles, saved posts, notifications) are not exposed in this live UI until real implementations exist. Media files are not supported in this release.
- Old offline cache retired; Nginx denies dotfiles. The previous repository included `site/.index.html.swp`: remove it from Git and do not expose it. Previous v0.3 tests are demo-specific; use the new tests instead.

## Apply on RHEL DEV
Use a clean `develop` working tree. Protect DEV via Cloudflare Access and restrict direct port 80 access to trusted networks. Do not expose production to this code. Have a verified PostgreSQL dump before upgrading.

```bash
cd /opt/mithly/mithlykh-app
git status --short
# If clean and all v0.4.1 changes committed, make an optional rollback tag if absent:
git tag -a v0.4.1 -m 'Stable authentication baseline' # skip if it exists
# Save Nginx config for rollback
cp -p default.conf /opt/mithly/backups/default.conf.v041.bak
# Use the uploaded zip; overwrite only files in this overlay.
unzip -o /tmp/mithly-v0.4.2-update.zip -x default.conf
# In-place write keeps existing bind-mounted file inode.
unzip -p /tmp/mithly-v0.4.2-update.zip default.conf > default.conf
git rm --ignore-unmatch site/.index.html.swp
docker compose config --quiet
docker compose up -d --no-deps --build api
# Wait for API healthy; then run:
docker exec mithly-api python smoke_test.py
docker exec mithly-api python social_smoke_test.py
docker exec mithly-web nginx -t && docker exec mithly-web nginx -s reload
curl -fsS http://localhost/api/health
```
If the build succeeds but health fails, inspect `docker compose logs --tail 100 api`. Do not run compose down -v. Run the synthetic smoke tests sparingly because they exercise rate limits. The social smoke test creates and cleans up two synthetic accounts; do not run concurrently with other smoke tests.

Open https://dev.mithlykh.com/ using HTTPS, hard refresh if necessary, sign in with existing account, then test a second account in private/incognito window. Create public and private posts; verify private isolation, comments and reactions, edit, delete and refresh persistence. The cookie is intentionally Secure; use the public HTTPS dev hostname for browser testing. API health should be 0.4.2. A Cloudflare Access login redirect is expected when not authenticated.

## Rollback
If Nginx config test fails: `cat /opt/mithly/backups/default.conf.v041.bak > default.conf` then `docker exec mithly-web nginx -t && docker exec mithly-web nginx -s reload`.
If application fails, restore tracked v0.4.1 source from the verified rollback tag or baseline commit, preserving secrets and PostgreSQL volume. Remove untracked new UI files only if needed, rebuild only `api`, reload Nginx. The additive schema can remain; do not drop tables or restore the old database dump unless explicitly deciding to discard post-upgrade data. Do not push to main until separately validated. 

## Verification status
Python syntax and Node syntax passed. Chromium DOM interactions with mocked fetch passed for registration, login, posting, emoji picker, reaction add/remove, comment, edit, delete and logout. Real browser navigation in the build sandbox is restricted. No Docker/PostgreSQL/Redis live integration was available in the build sandbox; run both smoke tests on your VM. This is a development release, not production-ready. Full production hardening, moderation, email/phone verification, recovery and resource limits remain necessary.
