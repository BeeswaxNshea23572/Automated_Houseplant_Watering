#!/usr/bin/env bash
# Build the ESP32 program that ships with the app (app/firmware/), for Settings -> "Update the plant waterer".
# No Wi-Fi details inside: every board keeps the Wi-Fi it saved. Run this after changing the ESP32 sketch.
#   bash tools/build_firmware.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLI="${ARDUINO_CLI:-arduino-cli}"
command -v "$CLI" >/dev/null || CLI="$HOME/.local/bin/arduino-cli"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cp -r "$ROOT/sketches/plant_watering_esp32" "$TMP/"
rm -rf "$TMP/plant_watering_esp32/arduino_secrets.h" "$TMP/plant_watering_esp32/build"
"$CLI" compile -b esp32:esp32:esp32 --output-dir "$TMP/out" "$TMP/plant_watering_esp32"
BIN="$ROOT/app/firmware/plant_watering_esp32.bin"
cp "$TMP/out/plant_watering_esp32.ino.bin" "$BIN"
FW="$(sed -n 's/^const char\* FW = "\([^"]*\)".*/\1/p' "$ROOT/sketches/plant_watering_esp32/plant_watering_esp32.ino")"
python3 - "$BIN" "$FW" <<'PY'
import hashlib, json, os, sys, time
path, fw = sys.argv[1], sys.argv[2]
data = open(path, "rb").read()
info = {"fw": fw, "board": "esp32", "file": os.path.basename(path), "size": len(data),
        "md5": hashlib.md5(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest(),
        "built": time.strftime("%Y-%m-%d")}
json.dump(info, open(os.path.join(os.path.dirname(path), "firmware.json"), "w"), indent=2)
print("built", fw, len(data), "bytes")
PY
