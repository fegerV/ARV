# Production deployment: Docker image

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


Use the repository-root `Dockerfile` only. Its `node:24-alpine` `admin-builder`
stage runs `npm ci && npm run build` and copies `static/admin-v2` into the
runtime image; the app runs as non-root `appuser` under gunicorn with a
`/api/health` HEALTHCHECK.

**PRODUCTION IS FORBIDDEN:** `Dockerfile.dev`, `docker-compose.yml` with
`docker-compose.override.yml`, `uvicorn --reload`, `npm run dev`, Vite watch.
The dev compose uses bind mounts, `DEBUG=true` and `npm run build -- --watch`.

## 0. Hard rules
- Deploy only a CI-verified SHA; record the run URL.
- PostgreSQL only; keep `ADMIN_V2_ENABLED=false` until cutover.
- Legacy `/admin` stays enabled; no source bind mounts in production.

## 1. Preflight and backups
- [ ] CI green: Backend, Admin v2, Dependency audit, PostgreSQL migrations,
      Docker smoke (disposable DB, `ADMIN_V2_ENABLED=true`).
- [ ] Backup and verify with `python -m app.cli.backup db` /
      `verify --from-file <artifact>`; also `backup media`; store off-host.
- [ ] Rehearse `alembic upgrade head` on a scratch DB restored via `pg_dump`.

## 2. Environment
- [ ] `cp .env.production.example .env.production`, replace every `CHANGE_ME_*`
      (SECRET_KEY, SESSION_SECRET_KEY, TOKEN_ENCRYPTION_KEY, MEDIA_URL_SECRET,
      ADMIN_DEFAULT_PASSWORD, DB/Redis passwords). Never commit the real file.
- [ ] For compose, `DATABASE_URL` host must be `postgres` and `REDIS_URL` host
      `redis` (the template uses `localhost` for host/venv installs).
- [ ] `ENVIRONMENT=production`, `DEBUG=false`, `LOG_LEVEL=INFO`,
      `PUBLIC_URL=https://ar.neuroimagen.ru`, same-origin CORS.
- [ ] Do not publish port 8000 directly; place behind Nginx/TLS.

## 3. Build and deploy
```bash
cd /opt/arv/app
docker build -f Dockerfile -t arv:6b563d2b53ede279d5fede3d34a0db2295a6ae65 .
docker compose -f docker-compose.prod.yml up -d --no-deps app
```
- [ ] Vue stage emits `static/admin-v2`; apt docker-clean workaround is in place.
- [ ] Run a single replica (or one-off migration container) for startup so
      migrations do not race; `docker compose exec app alembic current` →
      `20261203_1100_creation_idempotency`.
- [ ] Startup logs show `media_worker_started` and clean `defaults_seeded`
      (no `UniqueViolationError` with 4 gunicorn workers).

## 4. Nginx / TLS
Use `deploy/nginx/arv.conf` + security-headers snippet as in the venv guide;
upstream `127.0.0.1:8000`, `proxy_set_header Host/X-Real-IP/X-Forwarded-For/
X-Forwarded-Proto`; `nginx -t && systemctl reload nginx`.

## 5. Smoke, auth, bootstrap, QR
```bash
curl -fsS https://ar.neuroimagen.ru/api/health
curl -fsS https://ar.neuroimagen.ru/admin/login > /dev/null
curl -fsS https://ar.neuroimagen.ru/admin-v2 > /dev/null
curl -fsS https://ar.neuroimagen.ru/api/admin-v2/bootstrap
docker compose logs -f app
```
- [ ] Login/2FA works; logout clears both cookies; bootstrap `flags.admin_v2 == true`.
- [ ] Old QR: UUID/public link unchanged, manifest v1, old app plays video.
- [ ] New Admin v2 object: photo + video → QR PNG/SVG → manifest → media job `done`.

## 6. Rollback / restore
- [ ] Redeploy previous image tag, recreate the app container, **keep volumes**
      (`postgres_data`, `redis_data`, storage). Rollback deletes no media.
- [ ] `alembic downgrade` only if new columns are unused.
- [ ] Restore via `deploy/backup/restore.sh` / `recover.sh` from a verified
      artifact; rehearse with `restore-drill.sh`.
