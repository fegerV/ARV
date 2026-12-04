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

## Release evidence — 2026-12-01

[PR #126](https://github.com/fegerV/ARV/pull/126) completed automated stabilization
without modifying production. Candidate:
`92c897f063b5e8b3e69608a537fbe53f35fb4a99`.

- [Backend, dependency audit and PostgreSQL migrations/integration passed](https://github.com/fegerV/ARV/actions/runs/46534260240).
- [Admin v2 build, runtime audit and full Playwright journey passed](https://github.com/fegerV/ARV/actions/runs/46534260244).
- [Production image, fresh DB, drained queue, backup/restore, previous-schema upgrade and preserved media passed](https://github.com/fegerV/ARV/actions/runs/46534260294).
- [Android tests, lint, signed APK/AAB and signature validation passed](https://github.com/fegerV/ARV/actions/runs/46533039759) on `35a002cb011f83453ea404d333e6e4a22874df84`; Android source is unchanged in the candidate. Final checks/builds are available from the PR.

Migration head is `20261201_1000_nullable_vs_legacy`. It preserves legacy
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
