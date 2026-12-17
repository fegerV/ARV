# Production deployment: systemd + Nginx + Python venv

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


FastAPI runs under gunicorn/UvicornWorker from `/opt/arv/venv` on
`127.0.0.1:8000`; Nginx terminates TLS and serves `/static/` and `/storage/`.
Legacy `/admin` stays enabled.

## 0. Hard rules
- Deploy only the verified SHA whose CI run is linked in the change ticket.
- SQLite is rejected outside `test`; target must be PostgreSQL.
- Never use dev Dockerfile/compose, `--reload`, `npm run dev` or Vite watch.
- Keep `ADMIN_V2_ENABLED=false` until cutover; canary with
  `ADMIN_V2_COMPANY_IDS` if needed. Never remove legacy `/admin`.

## 1. Preflight and backups
- [ ] CI green for the SHA: Backend, Admin v2, Dependency audit, PostgreSQL
      migrations, Docker smoke. Record the run URL; stop if red.
- [ ] Backup and verify: `python -m app.cli.backup db` then
      `python -m app.cli.backup verify --from-file <artifact>`; also back up
      media (`backup media`) and store artifacts **off** the server.
      Confirm timers: `systemctl list-timers 'arv-backup*'`.
- [ ] Rehearse migrations on a scratch DB restored with `pg_dump`.

## 2. Host dependencies
- Python 3.11 (matching the production image base), system packages
  `gcc g++ libpq-dev postgresql-client curl ffmpeg libffi-dev libssl-dev build-essential`.
- **Node 24** (image uses `node:24-alpine`; `engines.node >= 22.12.0`).
  Verify `node --version` is 24.x before building.

## 3. Deploy
```bash
sudo -u arv bash -c 'cd /opt/arv/app && git fetch && git checkout 6b563d2b53ede279d5fede3d34a0db2295a6ae65'
sudo -u arv bash -c 'cd /opt/arv/app && source /opt/arv/venv/bin/activate && pip install --no-cache-dir -r requirements.txt'
sudo -u arv bash -c 'cd /opt/arv/app/admin-frontend && npm ci --no-audit --no-fund && npm run check && npm test && npm run build'
sudo -u arv bash -c 'cd /opt/arv/app && source /opt/arv/venv/bin/activate && alembic upgrade head && alembic current'
```
- [ ] `static/admin-v2/index.html` exists and is non-empty (one-shot build, no watch).
- [ ] `alembic current` shows `20261203_1100_creation_idempotency`.
- [ ] `.env` copied from `.env.production.example`, every `CHANGE_ME_*` replaced.
- [ ] `ADMIN_V2_ENABLED=true` added to the service environment only at cutover.

## 4. Restart and Nginx
```bash
sudo systemctl restart arv
sudo journalctl -u arv -n 100 --no-pager   # media_worker_started, clean defaults_seeded
sudo nginx -t && sudo systemctl reload nginx
```
- [ ] `deploy/nginx/arv.conf` installed + symlinked; security-headers snippet enabled.
- [ ] `location /static/` → `/opt/arv/app/static/`; `/storage/` → `/opt/arv/storage/`
      with `try_files $uri =404` and readable permissions.

## 5. Smoke, auth, bootstrap, QR
```bash
curl -fsS https://ar.neuroimagen.ru/api/health
curl -fsS https://ar.neuroimagen.ru/admin/login > /dev/null
curl -fsS https://ar.neuroimagen.ru/admin-v2 > /dev/null
curl -fsS https://ar.neuroimagen.ru/api/admin-v2/bootstrap
```
- [ ] Login with an existing admin; 2FA works; logout clears both cookies.
- [ ] Scan an **already issued** QR: UUID/public link unchanged, manifest v1 parses,
      old app plays the video.
- [ ] Create a test object in Admin v2: photo + video → QR PNG/SVG → manifest →
      a media job reaches `done`.
- [ ] Device-compatibility section renders (empty data is fine).

## 6. Rollback
- [ ] `git checkout <previous-sha>` + `systemctl restart arv`; keep the DB.
- [ ] `alembic downgrade <previous-revision>` only if new columns are unused.
- [ ] Restore only with `deploy/backup/restore.sh` / `recover.sh` from a verified
      artifact; rehearse with `restore-drill.sh` first.
