#!/usr/bin/env bash
# One-shot: put the Wi-Fi sketch on the GIGA, find its address, test it,
# then start the dashboard already connected to it.
#   bash setup-giga.sh            (GIGA plugged into this laptop by USB)
#   bash setup-giga.sh --no-upload  (sketch already on the GIGA; just connect)
set -euo pipefail

say()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
die()  { printf '\n\033[1;31mStopped: %s\033[0m\n' "$*"; exit 1; }

UPLOAD=1; [ "${1:-}" = "--no-upload" ] && UPLOAD=0

# ---------------------------------------------------------------- find the app folder
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$HERE/run.sh" ] && [ -d "$HERE/waterer" ]; then
  APP="$HERE"
else
  APP="$(dirname "$(find "$HOME" -path '*giga-waterer/app/run.sh' -not -path '*/.venv/*' 2>/dev/null | head -1)")"
  [ -f "$APP/run.sh" ] || die "can't find the giga-waterer/app folder. Unzip giga-waterer-app.zip first."
fi
SKETCH="$(cd "$APP/../sketches/plant_watering_wifi" && pwd)" || die "sketch folder missing next to $APP"
echo "App:    $APP"
echo "Sketch: $SKETCH"

# ---------------------------------------------------------------- Wi-Fi details
SECRETS="$SKETCH/arduino_secrets.h"
KEY="plants"
REUSE=n
if [ "$UPLOAD" = 1 ] && [ -f "$SECRETS" ]; then
  SAVED="$(sed -n 's/^#define WIFI_SSID *"\(.*\)"/\1/p' "$SECRETS")"
  read -r -p "Use the saved Wi-Fi settings (network: $SAVED)? [Y/n]: " A
  case "${A:-y}" in [Nn]*) ;; *) REUSE=y; KEY="$(sed -n 's/^#define API_KEY *"\(.*\)"/\1/p' "$SECRETS")" ;; esac
fi
if [ "$UPLOAD" = 1 ] && [ "$REUSE" = n ]; then
  say "Wi-Fi details for the GIGA (2.4 GHz network, not the one ending in 5G)"
  CUR=""
  command -v nmcli >/dev/null && CUR="$(nmcli -t -f active,ssid dev wifi 2>/dev/null | awk -F: '$1=="yes"{print $2; exit}')" || true
  read -r -p "Wi-Fi name [${CUR}]: " SSID; SSID="${SSID:-$CUR}"
  [ -n "$SSID" ] || die "no Wi-Fi name given"
  case "$SSID" in *5G|*5g|*5GHz|*-5|*_5) warn "That looks like a 5 GHz network. The GIGA only joins 2.4 GHz; use the name without 5G." ; read -r -p "Wi-Fi name: " SSID ;; esac
  read -r -s -p "Wi-Fi password: " PASS; echo
  read -r -p "App key [plants]: " K; KEY="${K:-plants}"
  esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
  cat > "$SECRETS" <<EOF
// Written by setup-giga.sh. Not committed to git.
#define WIFI_SSID "$(esc "$SSID")"
#define WIFI_PASS "$(esc "$PASS")"
#define API_KEY   "$(esc "$KEY")"
EOF
  chmod 600 "$SECRETS"
elif [ -f "$SECRETS" ]; then
  KEY="$(sed -n 's/^#define API_KEY *"\(.*\)"/\1/p' "$SECRETS")"
fi

# ---------------------------------------------------------------- arduino-cli
export PATH="$HOME/.local/bin:$PATH"
if [ "$UPLOAD" = 1 ]; then
  if ! command -v arduino-cli >/dev/null; then
    say "Installing arduino-cli into ~/.local/bin"
    mkdir -p "$HOME/.local/bin"
    curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh | BINDIR="$HOME/.local/bin" sh
  fi
  say "Installing the GIGA board package and DHT library (first time takes a few minutes)"
  arduino-cli core update-index >/dev/null
  arduino-cli core install arduino:mbed_giga
  arduino-cli lib install "DHT sensor library" "Adafruit Unified Sensor"
fi

# ---------------------------------------------------------------- find the USB port
find_port() {
  local p
  p="$(arduino-cli board list 2>/dev/null | awk '/[Gg][Ii][Gg][Aa]/{print $1; exit}')" || true
  [ -z "$p" ] && p="$(ls /dev/ttyACM* /dev/cu.usbmodem* 2>/dev/null | head -1)" || true
  printf '%s' "$p"
}

IP=""
if [ "$UPLOAD" = 1 ]; then
  say "Looking for the GIGA on USB (close the Arduino IDE's Serial Monitor if it's open)"
  PORT="$(find_port)"
  [ -n "$PORT" ] || die "no GIGA found on USB. Plug it in with a data USB-C cable and run this again."
  echo "Found it on $PORT"

  say "Compiling the Wi-Fi sketch"
  arduino-cli compile -b arduino:mbed_giga:giga "$SKETCH" \
    || die "the sketch didn't compile. Copy the red error lines above and send them to Claude."
  say "Uploading to the GIGA"
  arduino-cli upload -b arduino:mbed_giga:giga -p "$PORT" "$SKETCH" \
    || die "upload failed. Double-tap the GIGA's RESET button (green LED pulses) and run this again."

  say "Waiting for the GIGA to join Wi-Fi (up to 90 s)"
  for _ in $(seq 1 20); do PORT="$(find_port)"; [ -n "$PORT" ] && [ -e "$PORT" ] && break; sleep 1; done
  [ -r "$PORT" ] && [ -w "$PORT" ] || die "no permission to read $PORT. Run:  sudo usermod -aG dialout \$USER  then log out and back in, and run:  bash setup-giga.sh --no-upload"
  if [ "$(uname)" = Darwin ]; then stty -f "$PORT" 115200 raw -echo; else stty -F "$PORT" 115200 raw -echo -hupcl; fi
  exec 3<"$PORT"
  END=$((SECONDS + 90))
  while [ $SECONDS -lt $END ]; do
    IFS= read -r -t 5 LINE <&3 || continue
    LINE="${LINE//$'\r'/}"
    echo "  GIGA: $LINE"
    if [[ "$LINE" =~ ([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+) ]] && [ "${BASH_REMATCH[1]}" != "0.0.0.0" ]; then
      IP="${BASH_REMATCH[1]}"; break
    fi
  done
  exec 3<&-
fi

if [ -z "$IP" ]; then
  [ "$UPLOAD" = 1 ] && warn "Didn't see an address. If it kept saying 'Wi-Fi failed', the name/password is wrong or the network is 5 GHz only."
  read -r -p "Type the GIGA's address (from Serial Monitor, e.g. 192.168.1.57): " IP
  [ -n "$IP" ] || die "no address"
fi

# ---------------------------------------------------------------- test it over Wi-Fi
say "Testing http://$IP over Wi-Fi"
REPLY_TXT="$(curl -s -m 5 "http://$IP/status?k=$KEY" || true)"
case "$REPLY_TXT" in
  *giga-waterer*) echo "OK, the GIGA answered over Wi-Fi:"; echo "$REPLY_TXT" | head -c 300; echo ;;
  *"wrong key"*)  die "the GIGA answered but the key is wrong. Run again and use the key in $SECRETS." ;;
  *)              die "no answer from $IP. Laptop and GIGA must be on the same network (not a guest network); some routers block this ('AP/client isolation')." ;;
esac

# ---------------------------------------------------------------- start the app, connected
say "Starting the dashboard"
cd "$APP"
pkill -f "python -m waterer" 2>/dev/null || true
./run.sh --no-browser &
APP_PID=$!
trap 'kill $APP_PID 2>/dev/null' INT TERM
for _ in $(seq 1 120); do curl -s -o /dev/null http://127.0.0.1:8765/api/settings && break; sleep 1; done
BODY="$(IP="$IP" KEY="$KEY" python3 -c 'import json,os; print(json.dumps({"device_host":os.environ["IP"],"api_key":os.environ["KEY"],"air":855,"water":317}))')"
curl -s -o /dev/null -X POST -H 'content-type: application/json' -d "$BODY" http://127.0.0.1:8765/api/settings
URL=http://localhost:8765
(command -v xdg-open >/dev/null && xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || true
say "Connected to the GIGA at $IP. Dashboard: $URL   (Ctrl+C to stop)"
echo "Next time, just run:  cd \"$APP\" && ./run.sh"
wait $APP_PID
