#!/usr/bin/env bash
# DroidLab launcher — starts the web UI.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 ./dlab ui "$@"
