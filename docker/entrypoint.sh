#!/usr/bin/env sh
set -eu

mkdir -p "${UPLOAD_FOLDER:-/data/uploads}" "${LOG_DIR:-/data/logs}" /data

PROFILE="${HMS_PROFILE:-demo}"

if [ "${HMS_SEED_DEMO:-1}" = "1" ]; then
  flask hms init --profile "$PROFILE" --seed-demo
else
  flask hms init --profile "$PROFILE"
fi

if [ "${HMS_CREATE_ADMIN:-0}" = "1" ]; then
  if [ -n "${HMS_ADMIN_PASSWORD:-}" ]; then
    flask hms create-admin \
      --username "${HMS_ADMIN_USERNAME:-admin}" \
      --email "${HMS_ADMIN_EMAIL:-admin@example.local}" \
      --name "${HMS_ADMIN_NAME:-Administrador del sistema}" \
      --password "${HMS_ADMIN_PASSWORD}"
  else
    flask hms create-admin \
      --username "${HMS_ADMIN_USERNAME:-admin}" \
      --email "${HMS_ADMIN_EMAIL:-admin@example.local}" \
      --name "${HMS_ADMIN_NAME:-Administrador del sistema}"
  fi
fi

exec "$@"
