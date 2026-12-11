#!/bin/sh

set -eu

APP_ROLE="${APP_ROLE:-web}"

case "$APP_ROLE" in
    web)
        echo "Starting LyveSkin Web Service..."

        python manage.py collectstatic --noinput

        exec gunicorn skinc.wsgi:application \
            --bind "0.0.0.0:${PORT:-8000}" \
            --worker-class gthread \
            --workers 1 \
            --threads 4 \
            --timeout 120
        ;;

    worker)
        echo "Starting LyveSkin AI Worker..."

        exec python manage.py run_ai_worker \
            --poll-interval "${AI_WORKER_POLL_INTERVAL:-5}" \
            --stale-after "${AI_WORKER_STALE_AFTER:-180}"
        ;;

    *)
        echo "Invalid APP_ROLE: $APP_ROLE" >&2
        echo "Allowed values: web, worker" >&2
        exit 1
        ;;
esac
