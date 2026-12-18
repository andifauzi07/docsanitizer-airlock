#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

echo "============================================================"
echo "  DocSanitizer Airlock - Managerial Data & Decision Airlock"
echo "============================================================"

if [[ -x ".venv/bin/python" ]]; then
  exec ".venv/bin/python" launch.py "$@"
elif command -v python3 >/dev/null 2>&1; then
  exec python3 launch.py "$@"
elif command -v python >/dev/null 2>&1; then
  exec python launch.py "$@"
else
  echo "[ERROR] Python 3.11+ tidak ditemukan di perangkat ini."
  echo "Silakan pasang Python 3.11+ terlebih dahulu."
  exit 1
fi
