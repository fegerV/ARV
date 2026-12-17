# Server deployment — entry point

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


Two supported production paths; pick exactly one (steps are not interchangeable):

1. **systemd + Nginx + Python virtualenv** → [`DEPLOY_SYSTEMD_NGINX_VENV.md`](DEPLOY_SYSTEMD_NGINX_VENV.md).
   Admin v2 assets are built on the host with Node 24 into `static/admin-v2`.
2. **Production Docker image** → [`DEPLOY_DOCKER_PRODUCTION.md`](DEPLOY_DOCKER_PRODUCTION.md).
   Assets are baked into the image by the `admin-builder` stage.

Common rules: deploy only a CI-verified commit, keep `ADMIN_V2_ENABLED=false`
until cutover, and keep legacy `/admin` enabled during and after rollout.

**PRODUCTION IS FORBIDDEN:** `Dockerfile.dev`, `docker-compose.yml` +
`docker-compose.override.yml`, `uvicorn --reload`, `npm run dev`,
`npm run build -- --watch` (Vite watch). Those are development-only.

Do not change the production server as part of development/testing; deploy only
after the full checklist passes on a staged environment.

## Rollback quick reference

If a deploy must be reverted, do it in this order; do not improvise.

1. Stop new traffic: point Nginx upstream back to the previous release or
   re-enable maintenance mode; keep the database untouched.
2. Restore code: `git checkout <previous-tag>` (or redeploy the previous image tag)
   and rebuild Admin v2 assets (`npm ci && npm run build`) if the rollback spans
   the frontend.
3. Database: do NOT downgrade past the last common migration without a tested
   plan. If a migration was applied, run `alembic downgrade <target>` only after
   a backup; prefer restoring the pre-deploy DB dump (`deploy/backup/restore.sh`)
   into a fresh database and switching `DATABASE_URL`.
4. Media/storage: restore the pre-deploy storage volume from backup; verify QR
   codes and media URLs still resolve (signed URLs are path-bound, so old links
   keep working as long as the files return).
5. Android: never change `applicationId`, QR format or signing key; a server
   rollback does not require an app update. If an app update shipped, publish the
   previous APK/AAB only through the store, not a side channel.
6. Post-rollback checks: `/api/health`, admin login, one manifest fetch, one QR
   scan, one video playback; confirm no 5xx in logs for 15 minutes.
7. Record the rollback in the release ticket with SHA, time and reason.

## Release evidence — 2026-12-01

[PR #126](https://github.com/fegerV/ARV/pull/126) completed automated stabilization
without modifying production. Candidate:
`92c897f063b5e8b3e69608a537fbe53f35fb4a99`.

- [Backend, dependency audit and PostgreSQL migrations/integration passed](https://github.com/fegerV/ARV/actions/runs/46534260240).
- [Admin v2 build, runtime audit and full Playwright journey passed](https://github.com/fegerV/ARV/actions/runs/46534260244).
- [Production image, fresh DB, drained queue, backup/restore, previous-schema upgrade and preserved media passed](https://github.com/fegerV/ARV/actions/runs/46534260294).
- [Android tests, lint, signed APK/AAB and signature validation passed](https://github.com/fegerV/ARV/actions/runs/46533039759) on `35a002cb011f83453ea404d333e6e4a22874df84`; Android source is unchanged in the candidate. Final checks/builds are available from the PR.

Migration head is `20261203_1100_creation_idempotency`. It preserves legacy
schedule data and permits current ORM inserts; do not replace migration-based
verification with `create_all`. The populated-schema regression and authenticated
Docker API smoke both verified creating/editing schedules on PostgreSQL.

Container deployment uses PostgreSQL 15 and a bookworm production image with
`postgresql-client-15`. Keep dump/restore tools compatible with the target server;
the newer client from the floating Debian image emitted `transaction_timeout`,
which PostgreSQL 15 cannot restore. Systemd installations must independently match
their own PostgreSQL version.

Restore both the database and media storage. CI restored independent copies of
the storage volume, downloaded marker/photo/video/QR from each recovered instance,
and compared SHA-256 hashes plus UUID, public URL and edited schedule. A healthy
API or restored database rows alone are insufficient evidence of media recovery.

These checks use disposable CI data. Production backup/restore acceptance,
deployment and physical-device acceptance were not performed by this PR.
See [the acceptance report](ADMIN_V2_ACCEPTANCE_REPORT.md#release-stabilization-acceptance--2026-12-01)
for scope and retained compatibility.
