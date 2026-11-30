# Server deployment — entry point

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
