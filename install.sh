#!/usr/bin/env bash

# Build the React frontend so server.py can serve frontend/dist/.
# Re-run after pulling frontend changes. Running the server (foreground or
# under a process manager) is up to you; see README.
# Best-effort: a missing toolchain warns but does not abort, and server.py
# falls back to the legacy sessions-index.html.

set -euo pipefail

repo_dir="$(cd "$(dirname "$0")" && pwd)"
frontend_dir="$repo_dir/frontend"

if [[ ! -d "$frontend_dir" ]]; then
  echo "frontend/ not found — server.py will use the legacy single-file viewer"
  exit 0
fi

if command -v bun >/dev/null 2>&1; then
  pkg_mgr="bun"
elif command -v npm >/dev/null 2>&1; then
  pkg_mgr="npm"
else
  echo "warn: neither bun nor npm found — skipping frontend build"
  echo "server.py will fall back to sessions-index.html"
  exit 0
fi

echo "building frontend with $pkg_mgr …"
( cd "$frontend_dir" && "$pkg_mgr" install --silent && "$pkg_mgr" run build )
echo "built frontend/dist — reload the page (server.py reads it per request)"
