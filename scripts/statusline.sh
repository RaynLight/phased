#!/usr/bin/env bash
# Keep this wrapper alongside telemetry.py and storage.py in the plugin.
exec python3 -B "$(dirname "$0")/telemetry.py"
