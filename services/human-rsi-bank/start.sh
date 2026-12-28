#!/usr/bin/env bash
set -euo pipefail
export HRSI_DB_PATH="${HRSI_DB_PATH:-$PWD/data/bank.sqlite3}"
exec python3 -m service.api.app
