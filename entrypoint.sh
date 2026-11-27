#!/bin/bash
# Entry point script that runs database migrations before starting the application

set -e

# Wait for the configured PostgreSQL server. Deriving the target from
# DATABASE_URL keeps the image usable outside docker-compose, where the host is
# not necessarily named "postgres". Non-PostgreSQL URLs (disposable test DBs)
# skip the wait entirely.
if [[ "${DATABASE_URL:-}" == postgresql* ]]; then
  read -r DB_HOST DB_PORT DB_USER < <(python - <<'PY'
import os
from urllib.parse import urlsplit

parts = urlsplit(os.environ["DATABASE_URL"])
print(parts.hostname or "localhost", parts.port or 5432, parts.username or "postgres")
PY
)
  if [[ -z "${DB_HOST:-}" ]]; then
    >&2 echo "Could not determine PostgreSQL host from DATABASE_URL"
    exit 1
  fi
  echo "Waiting for PostgreSQL at ${DB_HOST}:${DB_PORT}..."
  until pg_isready -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER"; do
    >&2 echo "PostgreSQL is unavailable - sleeping"
    sleep 1
  done
  >&2 echo "PostgreSQL is up - continuing"
else
  echo "DATABASE_URL is not PostgreSQL; skipping pg_isready wait."
fi

# Run database migrations
echo "Running database migrations..."
cd /app
alembic upgrade head

# Start the application
echo "Starting application..."
exec "$@"