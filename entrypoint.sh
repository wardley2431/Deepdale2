#!/bin/sh
set -eu

python manage.py migrate --noinput
if [ "${SEED_CATALOGUE:-1}" = "1" ]; then
    python manage.py seed_catalogue
fi
if [ "${SEED_WSG:-1}" = "1" ]; then
    python manage.py seed_wsg
fi
python manage.py collectstatic --noinput

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-2}" \
    --timeout "${GUNICORN_TIMEOUT:-60}" \
    --access-logfile - \
    --error-logfile -
