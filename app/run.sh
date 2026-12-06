#!/usr/bin/env bash
# Start the GIGA Waterer dashboard (Ubuntu or macOS).
#   ./run.sh          talk to the real GIGA
#   ./run.sh --sim    try it with a simulated GIGA, no hardware needed
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
if [ ! -d .venv ]; then
  echo "First run: setting up (about a minute)..."
  "$PY" -m venv .venv || { echo "Could not make a virtual environment. On Ubuntu run: sudo apt install python3-venv"; exit 1; }
  .venv/bin/pip install --upgrade pip >/dev/null
fi
.venv/bin/pip install -q -r requirements.txt
exec .venv/bin/python -m waterer "$@"
