#!/usr/bin/env bash
# Bring newtube up to date and restart it: pull the new code, install dependencies, rebuild the web page, restart.
# Run from anywhere:  bash ~/newtube/deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1/4  pulling the new code"
git checkout -- uv.lock 2>/dev/null || true        # (uv rewrites this file on your machine; the pulled one is the right one)
git pull

echo "== 2/4  installing dependencies"
uv sync

echo "== 3/4  building the web page"
(cd frontend && npm install --no-audit --no-fund && npm run build)

echo "== 4/4  restarting"
if systemctl --user cat newtube >/dev/null 2>&1; then
  systemctl --user restart newtube
  echo "newtube restarted (service). Hard-refresh the browser (Ctrl+Shift+R) or reopen the app on your phone."
else
  # Not a service: stop any copy started by hand (it would hold port 8787), then start the new one here.
  pkill -f "newtube serve" 2>/dev/null && sleep 1 || true
  echo "starting newtube here (Ctrl+C stops it)..."
  exec uv run newtube serve
fi
