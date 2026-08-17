#!/usr/bin/env bash
# Safe cleanup only: removes interpreter caches, never runs/cases/oracle artifacts.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

find . -type d -name __pycache__ -prune -exec rm -rf {} +
find . -type f -name '*.pyc' -delete
printf '%s\n' 'safe_cleanup=ok (only __pycache__ and *.pyc removed)'
