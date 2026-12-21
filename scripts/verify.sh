#!/usr/bin/env bash
# ACL, sandbox, budget, router, gate, coverage and audit checks.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m atlas.cli verify
python -m pytest -q
python -m atlas.cli bench
