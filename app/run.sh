#!/usr/bin/env bash
# Start the GIGA Waterer dashboard (Ubuntu or macOS).
#   ./run.sh          talk to the real GIGA
#   ./run.sh --sim    try it with a simulated GIGA, no hardware needed
set -e
cd "$(dirname "$0")"

# ./run.sh --install-shortcut : add a "GIGA Waterer" icon to the Desktop (and the app menu on Linux)
if [ "${1:-}" = "--install-shortcut" ]; then
  HERE="$PWD"
  if [ "$(uname)" = Darwin ]; then
    f="$HOME/Desktop/GIGA Waterer.command"
    printf '#!/bin/bash\ncd "%s" && ./run.sh\n' "$HERE" > "$f"
    chmod +x "$f"
    echo "Added \"GIGA Waterer\" to your Desktop. Double-click it to start the app."
  else
    entry="[Desktop Entry]
Type=Application
Name=GIGA Waterer
Comment=Plant watering dashboard
Exec=bash -c \"cd '$HERE' && ./run.sh\"
Icon=$HERE/waterer/static/icon.svg
Terminal=true
Categories=Utility;"
    mkdir -p "$HOME/.local/share/applications"
    printf '%s\n' "$entry" > "$HOME/.local/share/applications/giga-waterer.desktop"
    if [ -d "$HOME/Desktop" ]; then
      printf '%s\n' "$entry" > "$HOME/Desktop/giga-waterer.desktop"
      chmod +x "$HOME/Desktop/giga-waterer.desktop"
      gio set "$HOME/Desktop/giga-waterer.desktop" metadata::trusted true 2>/dev/null || true
    fi
    echo "Added \"GIGA Waterer\" to your app menu and Desktop. (If the Desktop icon asks, choose \"Allow Launching\".)"
  fi
  exit 0
fi
PY=${PYTHON:-python3}
if [ ! -d .venv ]; then
  echo "First run: setting up (about a minute)..."
  "$PY" -m venv .venv || { echo "Could not make a virtual environment. On Ubuntu run: sudo apt install python3-venv"; exit 1; }
  .venv/bin/pip install --upgrade pip >/dev/null
fi
.venv/bin/pip install -q -r requirements.txt
exec .venv/bin/python -m waterer "$@"
