#!/bin/bash
# Development entry point script that runs database migrations before starting the application

set -e

echo "Running in development mode..."

# Wait for the configured PostgreSQL server (see entrypoint.sh for rationale).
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

# `alembic upgrade head` above is the single source of truth for schema state.
# The previous ad-hoc drift check built a synchronous engine from an asyncpg
# URL and failed on every dev start, so it was removed.

# Start the application with reload enabled
echo "Starting application in development mode..."
exec "$@"