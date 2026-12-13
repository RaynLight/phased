#!/usr/bin/env bash
# Keep non-Phased sessions cheap. A missing hook verdict never authorizes a pass.
set -eu
[[ -f "${CLAUDE_PROJECT_DIR:-$PWD}/.phased/state.json" ]] || exit 0
exec python3 -B "$(dirname "$0")/hook.py" "$@"
