#!/usr/bin/env bash
# Promote superadmin@email.com and set its password via the running API container.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

EMAIL="${1:-superadmin@email.com}"
PASSWORD="${2:-4e3w2q11423}"
SERVICE="${DOCKER_API_SERVICE:-api}"
SCRIPT="$ROOT_DIR/scripts/set_superadmin.py"

if [[ ! -f "$SCRIPT" ]]; then
  echo "Error: missing $SCRIPT" >&2
  exit 1
fi

if ! docker compose ps --status running --services 2>/dev/null | grep -qx "$SERVICE"; then
  echo "Error: docker compose service '$SERVICE' is not running." >&2
  echo "Start the stack first: docker compose up -d" >&2
  exit 1
fi

# Pipe script into the container so this works without rebuilding the API image.
docker compose exec -T "$SERVICE" python - \
  --email "$EMAIL" \
  --password "$PASSWORD" \
  --actor "set-superadmin-docker.sh" < "$SCRIPT"
