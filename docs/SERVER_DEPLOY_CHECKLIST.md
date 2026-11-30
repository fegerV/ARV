# Server deployment checklist (Admin v2 + V-Portal backend)

Applies to the verified commit `d3baa76`. Legacy `/admin` stays enabled during
and after the rollout.

## 1. Before touching production

- [ ] CI is green for this commit: Backend, Admin v2, Dependency audit,
      PostgreSQL migrations, Docker smoke. **Do not proceed if any is red** —
      record the run URL in the change ticket.
- [ ] Confirm the target DB is PostgreSQL (SQLite is rejected outside `test`).
- [ ] Take a real backup and verify it: `python -m app.cli.backup db` and
      `python -m app.cli.backup verify --from-file <artifact>`. Keep the artifact
      outside the server.
- [ ] Copy the current DB schema with `pg_dump` into a scratch database and run
      `alembic upgrade head` there first.

## 2. Deploy

```bash
cd /opt/arv/app
git fetch && git checkout d3baa76
export ADMIN_V2_ENABLED=true          # canary via ADMIN_V2_COMPANY_IDS if needed
alembic upgrade head
alembic current                       # must show 20261129_1000_add_analytics_event_id
```

- [ ] New migrations applied: `media_jobs`, `device_diagnostics`,
      `ar_analytics_events.event_id` (all additive).
- [ ] Restart the app; watch startup logs for `media_worker_started` / clean
      `defaults_seeded` (no `UniqueViolationError` with multiple workers).
- [ ] `/api/health` returns `{"status":"ok"}`.

## 3. Smoke after deploy

```bash
curl -fsS https://<host>/api/health
curl -fsS https://<host>/admin/login > /dev/null        # legacy admin alive
curl -fsS https://<host>/admin-v2 > /dev/null           # SPA deep link
```

- [ ] Log in with an existing admin; 2FA still works; logout clears both cookies.
- [ ] `/api/admin-v2/bootstrap` returns `flags.admin_v2 == true`.
- [ ] Scan one **already issued** QR: UUID/public link unchanged, manifest v1
      parses, video plays with the old app version.
- [ ] Create a test AR object through Admin v2: photo + video → QR PNG/SVG →
      manifest → a media job reaches `done` (check DB/metrics).
- [ ] Check device-compatibility section renders (empty data is fine).

## 4. Rollback

- [ ] App code: `git checkout <previous-sha>` and restart, keep the DB.
- [ ] Schema: `alembic downgrade <previous-revision>` only if the new columns
      are unused; the additive migrations are safe to leave in place.
- [ ] Media jobs pending from the new code are ignored by the old code; no
      media files are deleted by rollback.

## 5. Post-deploy

- [ ] Record deployed SHA and timestamp.
- [ ] Watch error rate and media-job failures for one release cycle.
- [ ] Do not disable legacy `/admin` until production acceptance is signed off.
