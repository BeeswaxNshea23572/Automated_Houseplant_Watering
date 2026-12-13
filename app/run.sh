#!/usr/bin/env bash
# Start the Plant Waterer dashboard (Linux or macOS). Works with the ESP32 or the GIGA version.
#   ./run.sh                     start it (finds the plant waterer on your Wi-Fi by itself)
#   ./run.sh --sim               try it with a simulated plant waterer, no hardware needed
#   ./run.sh --install-shortcut  add a "Plant Waterer" icon to the Desktop (and the app menu on Linux)
# On a Mac you can also double-click "Plant Waterer.command" in this folder.
set -euo pipefail
cd "$(dirname "$0")"
HERE="$PWD"
OS="$(uname)"

say() { printf '%s\n' "$*"; }
die() { say ""; say "  $*"; say ""; exit 1; }

if [ "${1:-}" = "--install-shortcut" ]; then
  if [ "$OS" = Darwin ]; then
    f="$HOME/Desktop/Plant Waterer.command"
    printf '#!/bin/bash\ncd "%s" && exec ./run.sh\n' "$HERE" > "$f"
    chmod +x "$f"
    say "Added \"Plant Waterer\" to your Desktop. Double-click it to start the app."
    say "(The first time, macOS may ask: right-click it, choose Open, then Open again.)"
  else
    entry="[Desktop Entry]
Type=Application
Name=Plant Waterer
Comment=Plant watering dashboard
Exec=bash -c \"cd '$HERE' && ./run.sh\"
Icon=$HERE/waterer/static/icon.svg
Terminal=true
Categories=Utility;"
    mkdir -p "$HOME/.local/share/applications"
    rm -f "$HOME/.local/share/applications/giga-waterer.desktop" "$HOME/Desktop/giga-waterer.desktop"
    printf '%s\n' "$entry" > "$HOME/.local/share/applications/plant-waterer.desktop"
    if [ -d "$HOME/Desktop" ]; then
      printf '%s\n' "$entry" > "$HOME/Desktop/plant-waterer.desktop"
      chmod +x "$HOME/Desktop/plant-waterer.desktop"
      gio set "$HOME/Desktop/plant-waterer.desktop" metadata::trusted true 2>/dev/null || true
    fi
    say "Added \"Plant Waterer\" to your app menu and Desktop. (If the Desktop icon asks, choose \"Allow Launching\".)"
  fi
  exit 0
fi

# ---- find Python 3.9 or newer
need_python() {
  if [ "$OS" = Darwin ]; then
    die "Python 3.9 or newer is needed. Install it from https://www.python.org/downloads/ (the macOS installer), then run this again."
  else
    die "Python 3.9 or newer is needed. On Ubuntu / Pop!_OS / Debian run:  sudo apt install python3 python3-venv"
  fi
}
PY=""
for c in "${PYTHON:-}" python3 python; do
  [ -n "$c" ] || continue
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
[ -n "$PY" ] || need_python

# ---- a private Python environment in .venv (rebuilt if the folder was copied from another computer)
VPY=.venv/bin/python
if [ -d .venv ] && ! "$VPY" -c 'import sys' >/dev/null 2>&1; then
  say "The app's Python environment is from another computer or an old Python: rebuilding it..."
  rm -rf .venv
fi
if [ ! -d .venv ]; then
  say "First run: setting up (about a minute, needs internet once)..."
  if ! "$PY" -m venv .venv; then
    rm -rf .venv
    [ "$OS" = Darwin ] && need_python
    die "Could not make a Python environment. On Ubuntu / Pop!_OS / Debian run:  sudo apt install python3-venv"
  fi
  "$VPY" -m pip install --upgrade pip >/dev/null 2>&1 || true
fi

# ---- install the libraries only when requirements.txt changed, so later starts work offline
if ! cmp -s requirements.txt .venv/.installed-requirements 2>/dev/null; then
  if "$VPY" -m pip install -q -r requirements.txt; then
    cp requirements.txt .venv/.installed-requirements
  else
    die "Couldn't download the app's libraries. Check this computer is online, then run this again."
  fi
fi

exec "$VPY" -m waterer "$@"
