#!/usr/bin/env bash
# One-command demo for POSIX shells. Windows: python -m atlas.cli demo
set -euo pipefail
cd "$(dirname "$0")/.."
python -m atlas.cli demo "$@"
echo
echo "Report: data/demo_report.html"
echo "Start the UI: python -m uvicorn atlas.api.app:app --host 127.0.0.1 --port 8080"
