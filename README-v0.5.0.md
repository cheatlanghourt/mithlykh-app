# Mithly v0.5.0 — Friends and social connections

Incremental update based on the generated v0.4.3 media release. If you changed the server's source locally since that release, review the archive diff before overwriting files. No changes to compose files, environment secrets, Nginx, media limits, database volume or port 80. Keep DEV behind Cloudflare Access. Existing posts retain their public-to-members or private visibility; following and friendship do not change post visibility or feed ranking.

## Deployment

1. Commit tested v0.4.3 changes and tag that release if not already tagged. Back up PostgreSQL using `pg_dump -Fc` outside the repository; verify the dump with `pg_restore -l`.
2. From `/opt/mithly/mithlykh-app` on develop with a clean working tree, extract backend first:
   `unzip -o /tmp/mithly-v0.5.0-connections-update.zip 'backend/*' README-v0.5.0.md test-v050-connections.py test-v043-media.py`
3. `docker compose -p mithly-web up -d --no-deps --build api`
4. Check `docker compose -p mithly-web ps`, API logs, and `curl -fsS http://localhost/api/health` (version 0.5.0). The startup schema creates `follows` and `friendships` without dropping tables.
5. Run `docker exec mithly-api python smoke_test.py`, `docker exec mithly-api python social_smoke_test.py`, `docker exec mithly-api python media_smoke_test.py`, and `docker exec mithly-api python connections_smoke_test.py` sequentially. Tests create and clean up synthetic accounts.
6. Only after tests pass, `unzip -o /tmp/mithly-v0.5.0-connections-update.zip 'site/*'`. Refresh browser (Ctrl+F5). No nginx reload or tunnel restart is needed. Test two accounts in separate browser sessions. Search needs at least 2 characters. Requests are shown in Friends > Requests. Check outgoing, acceptance, cancel, decline, unfriend and follow independently.
7. Commit named files and push develop; verify no secret files are staged. Tag v0.5.0 only after successful deployment.

## API

- GET /api/people?view=search|friends|incoming|outgoing|followers|following&q=...&limit=20&before=... (authenticated; cursor pagination)
- GET /api/people/{target} (member identity, bio and relationship)
- PUT /api/people/{target}/follow; DELETE same path (independent from friendship)
- POST /api/people/{target}/friend with JSON action=request|accept|decline|cancel|unfriend

One canonical pair per friendship prevents duplicate/crossed requests. Only the recipient can accept/decline and only the sender can cancel. Existing cookie authentication and origin validation apply. New read operations are rate limited and mutations use the existing write limit. Search does not return passwords, sessions or contact details. Member bio and names are visible to authenticated members.

## Rollback

If the API fails, retain all DB volumes. Restore the v0.4.3 tracked files from its verified release tag, then rebuild only api; the two new tables are additive and can remain. Do not use `docker compose down -v`. Restoring a full old DB dump would discard newer activity, so do that only with a deliberate recovery plan. Do not revert unrelated local changes. 

## Validation and limitations

Python and JS syntax, mocked Chromium connection flow, and existing mocked media UI regression tested locally. No live PostgreSQL, Redis or Docker integration environment here; execute all container smoke tests on the VM. No friend-only posts, personalized following feed, push notification, blocking/reporting, profile picture, or chat yet. Search is basic substring matching, appropriate for small private DEV, not tuned for large member directories. Member directory should not be exposed publicly before abuse controls, verification and privacy settings are ready.
