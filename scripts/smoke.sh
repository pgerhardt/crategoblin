#!/usr/bin/env bash
# Before a deploy: end-to-end smoke test on a throwaway copy of the app (scripts/smoke.py).
# Waits its turn on GPU 1 with other guarded jobs; exits non-zero if anything failed.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
exec .venv/bin/python -m crategoblin.cli guard --resource gpu1 -- .venv/bin/python scripts/smoke.py "$@"
