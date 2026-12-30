#!/usr/bin/env bash
# Local test backend. Never touches the database, storage or payments in .env:
# real environment variables win over .env, and the ones below are blanked.
#
#   ./run_local.sh                 start on port 8001
#   ./run_local.sh migrate         run any manage.py command the same way
#
# Data lives in phone_test.sqlite3. Delete that file to start again.
# Set LAN_IP if the wrong address is picked, PORT for another port.
set -euo pipefail
cd "$(dirname "$0")"

LAN_IP="${LAN_IP:-$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')}"
export DATABASE_URL="sqlite:///$PWD/phone_test.sqlite3"
export REDIS_URL= AWS_ACCESS_KEY_ID= AWS_SECRET_ACCESS_KEY= AWS_STORAGE_BUCKET_NAME=
export MONNIFY_API_KEY= MONNIFY_SECRET_KEY= MONNIFY_CONTRACT_CODE= BREVO_API_KEY= AWS_S3_ENDPOINT_URL=
export EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend EMAIL_HOST=
export ENVIRONMENT=development DEBUG=True MAINTENANCE_MODE=False PYTHONUNBUFFERED=1
export ALLOWED_HOSTS="localhost,127.0.0.1,$LAN_IP"

if [ $# -gt 0 ]; then exec python3 manage.py "$@"; fi
echo "Phone address: http://$LAN_IP:${PORT:-8001}/api"
exec python3 manage.py runserver --noreload "0.0.0.0:${PORT:-8001}"
