#!/usr/bin/env bash
# Pulls origin/main and rebuilds the stack when a new commit appears.
# Usage: autodeploy.sh [--force]
set -euo pipefail

REPO_DIR="${REPO_DIR:-/opt/nutrition-tracker}"
BRANCH="${BRANCH:-main}"
STATE_DIR="${STATE_DIR:-/var/lib/nutrition-autodeploy}"
STATE_FILE="$STATE_DIR/deployed"

mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/lock"
flock -n 9 || exit 0

cd "$REPO_DIR"
git fetch --quiet origin "$BRANCH"
target="$(git rev-parse "origin/$BRANCH")"
deployed="$(cat "$STATE_FILE" 2>/dev/null || true)"

if [[ "$target" == "$deployed" && "${1:-}" != "--force" ]]; then
  exit 0
fi

echo "Deploying ${deployed:-<none>} -> $target"
# .env is git-ignored, so the hard reset keeps it.
git reset --hard --quiet "$target"
docker compose up -d --build --remove-orphans
# The Caddyfile is bind-mounted, so compose does not restart Caddy when only that file changes.
if [[ -n "$(docker compose ps -q caddy 2>/dev/null)" ]]; then
  docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile
fi
docker image prune -f >/dev/null
echo "$target" > "$STATE_FILE"
echo "Deployed $target ($(git log -1 --format=%s))"
