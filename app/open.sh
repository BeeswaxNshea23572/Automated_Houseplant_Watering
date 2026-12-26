#!/bin/sh
# What the Plant Waterer desktop icon runs (1 Setup -> Desktop icon): opens the app in your browser.
# It opens the copy that's already running, or the background copy (started again if it had stopped),
# or else starts the app with no terminal window.
cd "$(dirname "$0")" || exit 1
# a Mac starts icons with a short PATH: add where Python is usually installed
PATH="$PATH:/Library/Frameworks/Python.framework/Versions/Current/bin:/opt/homebrew/bin:/usr/local/bin"
export PATH
if [ -x .venv/bin/python ] && .venv/bin/python -c "import fastapi, uvicorn, httpx" >/dev/null 2>&1; then
  exec .venv/bin/python -m waterer --open "$@"
fi
exec bash ./run.sh --open "$@"        # first start, or the libraries need setting up
