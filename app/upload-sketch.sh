#!/usr/bin/env bash
# Put the plant waterer's program (sketch) on the board, find the board on your Wi-Fi, test it,
# then start the app already connected to it. Everyday use doesn't need this: the app updates the
# ESP32 over Wi-Fi (Setup tab). Use it for the very first upload, or to recover a board.
#
# SAFETY (ESP32): never plug in the USB cable while the 12 V adapter is plugged in. First unplug the
# 12 V adapter, then move the red VIN wire from 8e to 3e, then plug in USB (build deck: "Connecting by USB").
#   bash upload-sketch.sh            (GIGA plugged into this laptop by USB)
#   bash upload-sketch.sh --no-upload  (sketch already on the GIGA; just connect)
#   bash upload-sketch.sh --gift       (upload with NO Wi-Fi details inside, for giving it away:
#                                     the new owner sets Wi-Fi from their phone)
#   add --esp32 to any of these for the ESP32 board instead of the GIGA,
#   e.g.  bash upload-sketch.sh --esp32 --gift
#   bash upload-sketch.sh --esp32 --wifi   (ESP32 only: upload over Wi-Fi, no USB cable;
#                                         needs one USB upload of this sketch first)
set -euo pipefail

say()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
die()  { printf '\n\033[1;31mStopped: %s\033[0m\n' "$*"; exit 1; }

UPLOAD=1; GIFT=0; BOARD=giga; OTA=0
for a in "$@"; do
  case "$a" in
    --no-upload) UPLOAD=0 ;;
    --gift) GIFT=1 ;;
    --esp32) BOARD=esp32 ;;
    --wifi) OTA=1 ;;
    *) die "unknown option $a (use --no-upload, --gift, --esp32, --wifi)" ;;
  esac
done
[ "$OTA" = 1 ] && [ "$BOARD" != esp32 ] && die "Wi-Fi uploads are for the ESP32: add --esp32"
[ "$OTA" = 1 ] && [ "$UPLOAD" = 0 ] && die "--wifi is for uploading; leave out --no-upload"
if [ "$BOARD" = esp32 ]; then
  BNAME=ESP32
  SKETCH_NAME=plant_watering_esp32; FQBN=esp32:esp32:esp32; CORE=esp32:esp32
  CORE_URL=https://espressif.github.io/arduino-esp32/package_esp32_index.json
  UPLOAD_HELP="hold the board's BOOT button while the upload starts, then let go"
else
  BNAME=GIGA
  SKETCH_NAME=plant_watering_wifi; FQBN=arduino:mbed_giga:giga; CORE=arduino:mbed_giga; CORE_URL=""
  UPLOAD_HELP="double-tap the GIGA's RESET button (green LED pulses)"
fi

# ---------------------------------------------------------------- find the app folder
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$HERE/run.sh" ] && [ -d "$HERE/waterer" ]; then
  APP="$HERE"
else
  APP="$(dirname "$(find "$HOME" -path '*giga-waterer/app/run.sh' -not -path '*/.venv/*' 2>/dev/null | head -1)")"
  [ -f "$APP/run.sh" ] || die "can't find the giga-waterer/app folder. Unzip giga-waterer-app.zip first."
fi
SKETCH="$(cd "$APP/../sketches/$SKETCH_NAME" && pwd)" || die "sketch folder $SKETCH_NAME missing next to $APP"
echo "App:    $APP"
echo "Sketch: $SKETCH"

# ---------------------------------------------------------------- Wi-Fi details
SECRETS="$SKETCH/arduino_secrets.h"
KEY="plants"
REUSE=n
if [ "$GIFT" = 1 ]; then
  REUSE=y      # gift build: no Wi-Fi details at all
elif [ "$OTA" = 1 ]; then
  REUSE=y      # Wi-Fi upload: no questions; the board keeps the Wi-Fi it saved (that wins over anything baked in)
elif [ "$UPLOAD" = 1 ] && [ -f "$SECRETS" ]; then
  SAVED="$(sed -n 's/^#define WIFI_SSID *"\(.*\)"/\1/p' "$SECRETS")"
  read -r -p "Use the saved Wi-Fi settings (network: $SAVED)? [Y/n]: " A
  case "${A:-y}" in [Nn]*) ;; *) REUSE=y; KEY="$(sed -n 's/^#define API_KEY *"\(.*\)"/\1/p' "$SECRETS")" ;; esac
fi
if [ "$UPLOAD" = 1 ] && [ "$REUSE" = n ]; then
  say "Wi-Fi details for the $BNAME (2.4 GHz network, not the one ending in 5G)"
  CUR=""
  command -v nmcli >/dev/null && CUR="$(nmcli -t -f active,ssid dev wifi 2>/dev/null | awk -F: '$1=="yes"{print $2; exit}')" || true
  read -r -p "Wi-Fi name [${CUR}]: " SSID; SSID="${SSID:-$CUR}"
  [ -n "$SSID" ] || die "no Wi-Fi name given"
  case "$SSID" in *5G|*5g|*5GHz|*-5|*_5) warn "That looks like a 5 GHz network. The $BNAME only joins 2.4 GHz; use the name without 5G." ; read -r -p "Wi-Fi name: " SSID ;; esac
  read -r -s -p "Wi-Fi password: " PASS; echo
  read -r -p "App key [plants]: " K; KEY="${K:-plants}"
  esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
  cat > "$SECRETS" <<EOF
// Written by upload-sketch.sh. Not committed to git.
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
  say "Installing the $BNAME board package and DHT library (first time takes a few minutes)"
  arduino-cli core update-index >/dev/null
  if [ -n "$CORE_URL" ]; then
    arduino-cli core update-index --additional-urls "$CORE_URL" >/dev/null
    arduino-cli core install "$CORE" --additional-urls "$CORE_URL"
  else
    arduino-cli core install "$CORE"
  fi
  arduino-cli lib install "DHT sensor library" "Adafruit Unified Sensor"
fi

# ---------------------------------------------------------------- find the USB port
find_port() {
  local p
  if [ "$BOARD" = esp32 ]; then
    # ESP32 dev boards use a USB-serial chip (CP2102 or CH340): /dev/ttyUSB0 on Linux
    # and /dev/cu.usbserial-... (or cu.SLAB_USBtoUART / cu.wchusbserial...) on a Mac
    p="$(ls /dev/ttyUSB* /dev/cu.usbserial* /dev/cu.SLAB_USBtoUART /dev/cu.wchusbserial* /dev/ttyACM* /dev/cu.usbmodem* 2>/dev/null | head -1)" || true
  else
    p="$(arduino-cli board list 2>/dev/null | awk '/[Gg][Ii][Gg][Aa]/{print $1; exit}')" || true
    [ -z "$p" ] && p="$(ls /dev/ttyACM* /dev/cu.usbmodem* 2>/dev/null | head -1)" || true
  fi
  printf '%s' "$p"
}

# ---------------------------------------------------------------- finding the board on the network
scan_net() {
  local me net
  me="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')" || true
  [ -z "$me" ] && me="$(ipconfig getifaddr en0 2>/dev/null || true)"
  [ -n "$me" ] || return 0
  net="${me%.*}"
  seq 1 254 | xargs -P 64 -I{} sh -c 'r=$(curl -s -m 2 "http://'"$net"'.{}/status?k='"$KEY"'" 2>/dev/null); case "$r" in *giga-waterer*|*"wrong key"*) echo "'"$net"'.{}";; esac' | head -1 || true
}
app_up()        { curl -s -o /dev/null -m 3 http://127.0.0.1:8765/api/settings 2>/dev/null; }
app_connected() { grep -q '"connected":true' <<<"$(curl -s -m 3 http://127.0.0.1:8765/api/live 2>/dev/null)"; }
app_get()       { curl -s -m 3 http://127.0.0.1:8765/api/settings 2>/dev/null \
                    | python3 -c 'import json,sys; print(json.load(sys.stdin)["settings"].get(sys.argv[1], ""))' "$1" 2>/dev/null || true; }
is_board()      { grep -q giga-waterer <<<"$(curl -s -m 3 "http://$1/status?k=$KEY" 2>/dev/null)"; }
find_board() {     # the running app's address, then plantwaterer.local, then a scan
  local h
  if app_connected; then
    h="$(app_get device_host)"
    if [ -n "$h" ] && is_board "$h"; then printf '%s' "$h"; return; fi
  fi
  h="$(python3 -c 'import socket; print(socket.gethostbyname("plantwaterer.local"))' 2>/dev/null)" || true
  if [ -n "$h" ] && is_board "$h"; then printf '%s' "$h"; return; fi
  scan_net
}
arduino_data() {   # where arduino-cli keeps board packages
  local d
  d="$(arduino-cli config get directories.data 2>/dev/null)" || true
  [ -d "$d" ] || d="$(arduino-cli config dump 2>/dev/null | awk '$1=="data:"{print $2; exit}')"
  [ -d "$d" ] || { [ "$(uname)" = Darwin ] && d="$HOME/Library/Arduino15" || d="$HOME/.arduino15"; }
  [ -d "$d" ] || d="$HOME/Library/Arduino15"
  printf '%s' "$d"
}
gift_note() {
  SETUP_IP=192.168.3.1; [ "$BOARD" = esp32 ] && SETUP_IP=192.168.4.1
  echo "Print docs/quick-start.html (one page) for the new owner: it shows where to download the app."
  echo "They plug in the power adapter, join the Wi-Fi \"Plant-Waterer-Setup\" (password plantsetup);"
  echo "the setup page opens by itself on most phones, or they open http://$SETUP_IP."
}

# ---------------------------------------------------------------- upload over Wi-Fi (ESP32)
IP=""
if [ "$UPLOAD" = 1 ] && [ "$OTA" = 1 ]; then
  if app_connected; then K2="$(app_get api_key)"; [ -n "$K2" ] && KEY="$K2"; fi   # the key the board uses now
  say "Looking for the ESP32 on your Wi-Fi"
  IP="$(find_board)"
  [ -n "$IP" ] || die "the ESP32 isn't answering on this network. Is it plugged in, with its blue light off? Is the laptop on the same Wi-Fi? The first upload of this sketch has to go over USB (build deck Step 13)."
  echo "Found it at $IP"
  BUILD="$SKETCH"
  if [ "$GIFT" = 1 ]; then          # build from a copy with no arduino_secrets.h
    BUILD="$(mktemp -d)/$SKETCH_NAME"; mkdir -p "$BUILD"; cp "$SKETCH/$SKETCH_NAME.ino" "$BUILD/"
  fi
  OUT="$(mktemp -d)"
  say "Compiling the Wi-Fi sketch"
  arduino-cli compile -b "$FQBN" --output-dir "$OUT" "$BUILD" \
    || die "the sketch didn't compile. Copy the red error lines above and send them to Claude."
  BIN="$OUT/$SKETCH_NAME.ino.bin"
  MD5="$( (md5sum "$BIN" 2>/dev/null || md5 -r "$BIN") | awk '{print $1}')"
  say "Sending it over Wi-Fi to $IP (the pump stops; the board restarts when it's done)"
  # This computer sends the file to the board (POST /update), so its firewall needn't let anything in.
  CODE="$(curl -s -o "$OUT/reply" -w '%{http_code}' -m 300 -F "firmware=@$BIN;type=application/octet-stream" \
          "http://$IP/update?k=$KEY&md5=$MD5" || true)"
  case "$CODE" in
    200) echo "Sent." ;;
    403) die "the ESP32 refused the key. Use the key in the app's Setup tab, under Connection (or in $SECRETS)." ;;
    404)                                      # a board running a program from before /update: the older way
      warn "The program on the ESP32 is older; using the older upload method, which needs the board to connect back to this computer."
      ESPOTA="$(find "$(arduino_data)/packages/esp32/hardware/esp32" -name espota.py 2>/dev/null | { sort -V 2>/dev/null || sort; } | tail -1)"   # older macOS sort has no -V
      [ -n "$ESPOTA" ] || die "can't find espota.py. Upload once over USB instead (leave out --wifi)."
      OTA_BACK=3233
      if ! python3 "$ESPOTA" -i "$IP" -p 3232 -P "$OTA_BACK" -a "$KEY" -r -f "$BIN"; then
        die "the Wi-Fi upload didn't go through: this computer's firewall probably blocked the board connecting back. Upload once over USB instead (leave out --wifi, build deck Step 13); after that, Wi-Fi updates need no firewall changes."
      fi ;;
    000) die "no answer from the ESP32 at $IP. Is it on, and connected in the app?" ;;
    *)   die "the ESP32 didn't take the new program ($(head -c 200 "$OUT/reply" 2>/dev/null)): the old one keeps running." ;;
  esac

  if [ "$GIFT" = 1 ]; then
    say "Gift build uploaded: no Wi-Fi details inside"
    echo "Wiping the Wi-Fi saved on the ESP32..."
    WIPED=0
    for _ in $(seq 1 15); do
      sleep 3
      if grep -q '"ok": *true' <<<"$(curl -s -m 3 "http://$IP/wifi?forget=1&k=$KEY" 2>/dev/null)"; then WIPED=1; break; fi
    done
    if [ "$WIPED" = 1 ]; then echo "Done: it's restarting into setup mode (blue light blinks slowly)."
    else echo "It didn't come back on your Wi-Fi, so it had none saved: it's in setup mode now (blue light blinks slowly)."; fi
    gift_note
    exit 0
  fi

  say "Waiting for the ESP32 to restart and rejoin Wi-Fi"
  sleep 5
  for _ in $(seq 1 30); do is_board "$IP" && break; sleep 2; done
fi
# ---------------------------------------------------------------- upload over USB
if [ "$UPLOAD" = 1 ] && [ "$OTA" = 0 ]; then
  say "Looking for the board on USB (close the Arduino IDE's Serial Monitor if it's open)"
  [ "$BOARD" = esp32 ] && warn "ESP32 on USB: the red VIN wire must be parked in 3e, moved with the 12 V adapter out (build deck Step 13)."
  PORT="$(find_port)"
  [ -n "$PORT" ] || die "no board found on USB. Plug it in with a data cable (not charge-only) and run this again. On Linux, if you just ran usermod -aG dialout, log out and back in first."
  echo "Found it on $PORT"

  BUILD="$SKETCH"
  if [ "$GIFT" = 1 ]; then
    # build from a copy with no arduino_secrets.h, so your Wi-Fi password isn't given away
    BUILD="$(mktemp -d)/$SKETCH_NAME"
    mkdir -p "$BUILD"
    cp "$SKETCH/$SKETCH_NAME.ino" "$BUILD/"
    if [ -n "$(curl -s -m 3 http://127.0.0.1:8765/api/live 2>/dev/null | grep -o '"connected":true')" ]; then
      echo "Wiping the Wi-Fi saved on the $BNAME (through the running app)..."
      curl -s -m 5 -X POST -H 'content-type: application/json' -d '{}' http://127.0.0.1:8765/api/wifi/forget >/dev/null || true
      sleep 3
      PORT="$(find_port)"
    fi
  fi
  say "Compiling the Wi-Fi sketch"
  arduino-cli compile -b "$FQBN" "$BUILD" \
    || die "the sketch didn't compile. Copy the red error lines above and send them to Claude."
  say "Uploading to the $BNAME"
  arduino-cli upload -b "$FQBN" -p "$PORT" "$BUILD" \
    || die "upload failed. Try again; if it keeps failing, $UPLOAD_HELP."

  if [ "$GIFT" = 1 ]; then
    say "Gift build uploaded: no Wi-Fi details inside"
    echo "Soon the board's blue light blinks slowly: it's waiting to be set up."
    gift_note
    echo
    echo "If the $BNAME had Wi-Fi saved from its setup page, wipe it first: start the app, then"
    echo "Setup tab -> \"Wipe the plant waterer's Wi-Fi\". (The script did this for you if the app was running.)"
    exit 0
  fi

  say "Waiting for the board to restart and join Wi-Fi"
  sleep 8
  for _ in $(seq 1 20); do PORT="$(find_port)"; [ -n "$PORT" ] && [ -e "$PORT" ] && break; sleep 1; done
  # Pop!_OS/Ubuntu's ModemManager grabs new USB serial ports for a few seconds; keep trying.
  OPENED=0
  if [ -n "$PORT" ] && [ -r "$PORT" ]; then
    for _ in $(seq 1 15); do
      if { if [ "$(uname)" = Darwin ]; then stty -f "$PORT" 115200 raw -echo; else stty -F "$PORT" 115200 raw -echo -hupcl; fi; } 2>/dev/null \
         && { exec 3<"$PORT"; } 2>/dev/null; then OPENED=1; break; fi
      sleep 1
    done
  fi
  if [ "$OPENED" = 1 ]; then
    echo "Reading the $BNAME's messages (up to 60 s)..."
    END=$((SECONDS + 60))
    while [ $SECONDS -lt $END ]; do
      IFS= read -r -t 5 LINE <&3 || continue
      LINE="${LINE//$'\r'/}"
      echo "  $BNAME: $LINE"
      case "$LINE" in *"SETUP MODE"*) SETUP_SEEN=1; break ;; esac   # its own setup network, not your Wi-Fi
      if [[ "$LINE" =~ ([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+) ]] && [ "${BASH_REMATCH[1]}" != "0.0.0.0" ]; then
        IP="${BASH_REMATCH[1]}"; break
      fi
    done
    exec 3<&- || true
    if [ "${SETUP_SEEN:-0}" = 1 ]; then
      NET="$(sed -n 's/^#define WIFI_SSID *"\(.*\)"/\1/p' "$SECRETS" 2>/dev/null)"
      warn "The $BNAME couldn't join the Wi-Fi \"$NET\": the name or password is wrong, or it's a 5 GHz network."
      echo "No need to upload again. Open the app and click \"Set up its Wi-Fi\":"
      echo "  bash run.sh"
      echo "Pick your home Wi-Fi (the one ending in 2G, not 5G) and type the password this laptop uses for it."
      echo "(Or from a phone: join \"Plant-Waterer-Setup\", password plantsetup, then open http://192.168.4.1.)"
      exit 1
    fi
  else
    warn "Couldn't read the $BNAME over USB (port busy). That's OK: searching the network instead."
  fi
fi

if [ -z "$IP" ]; then
  say "Searching your network for the $BNAME (up to 2 minutes)"
  for _ in 1 2 3 4; do
    IP="$(scan_net)"
    [ -n "$IP" ] && { echo "Found it at $IP"; break; }
    sleep 15
  done
fi

if [ -z "$IP" ]; then
  warn "Couldn't find the $BNAME on the network. Most likely the Wi-Fi name or password is wrong, or it's a 5 GHz network."
  warn "To check: open the Arduino IDE, Tools > Serial Monitor at 115200, and see what it prints."
  read -r -p "Type the $BNAME's address if you know it (or press Enter to stop): " IP
  [ -n "$IP" ] || die "$BNAME not found. Run again with the right Wi-Fi details."
fi

# ---------------------------------------------------------------- test it over Wi-Fi
say "Testing http://$IP over Wi-Fi"
REPLY_TXT="$(curl -s -m 5 "http://$IP/status?k=$KEY" || true)"
case "$REPLY_TXT" in
  *giga-waterer*) echo "OK, the $BNAME answered over Wi-Fi:"; echo "$REPLY_TXT" | head -c 300; echo ;;
  *"wrong key"*)  die "the $BNAME answered but the key is wrong. Run again and use the key in $SECRETS." ;;
  *)              die "no answer from $IP. Laptop and $BNAME must be on the same network (not a guest network); some routers block this ('AP/client isolation')." ;;
esac

# ---------------------------------------------------------------- start the app, connected
if [ "$OTA" = 1 ] && app_up; then
  say "Done: the new sketch is running on the ESP32 at $IP"
  echo "The app is already open and picks the board up again by itself: http://localhost:8765"
  exit 0
fi
say "Starting the dashboard"
cd "$APP"
pkill -f "python -m waterer" 2>/dev/null || true
./run.sh --no-browser &
APP_PID=$!
trap 'kill $APP_PID 2>/dev/null' INT TERM
for _ in $(seq 1 120); do curl -s -o /dev/null http://127.0.0.1:8765/api/settings && break; sleep 1; done
# address and key only: your calibration (in air / in water) survives re-uploads
BODY="$(IP="$IP" KEY="$KEY" python3 -c 'import json,os; print(json.dumps({"device_host":os.environ["IP"],"api_key":os.environ["KEY"]}))')"
curl -s -o /dev/null -X POST -H 'content-type: application/json' -d "$BODY" http://127.0.0.1:8765/api/settings
URL=http://localhost:8765
(command -v xdg-open >/dev/null && xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || true
say "Connected to the $BNAME at $IP. Dashboard: $URL   (Ctrl+C to stop)"
echo "Next time, just run:  cd \"$APP\" && ./run.sh"
wait $APP_PID
