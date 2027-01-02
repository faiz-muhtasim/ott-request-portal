#!/bin/sh
set -e

echo "Waiting for PostgreSQL at ${DB_HOST:-db}:${DB_PORT:-5432}..."
python - <<'PY'
import os, socket, time

host = os.environ.get("DB_HOST", "db")
port = int(os.environ.get("DB_PORT", "5432"))

for _ in range(30):
    try:
        with socket.create_connection((host, port), timeout=2):
            print("PostgreSQL is reachable.")
            break
    except OSError:
        time.sleep(1)
else:
    raise SystemExit("Timed out waiting for PostgreSQL.")
PY

echo "Applying database migrations..."
python manage.py migrate --noinput

echo "Collecting static files..."
python manage.py collectstatic --noinput

exec "$@"
