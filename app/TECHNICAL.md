# Plant Waterer: technical notes

For tinkerers: how the app and the board work, uploading the board's program by USB, and the safety built in. Everyday use is in **[USER_GUIDE.md](USER_GUIDE.md)**; installing is in **[INSTALL.md](INSTALL.md)**.

## How the pieces fit

| Part | Where | What it does |
|---|---|---|
| Board program (sketch) | `sketches/plant_watering_esp32` (ESP32) · `sketches/plant_watering_wifi` (GIGA) | Reads the sensors, waters on its own once a plan is saved (watering is off on a new board), and serves a small HTTP API on port 80 (`/status /events /config /hold /run /stop /reset /wifi /update`, key in `k`). In setup mode it offers the **Plant-Waterer-Setup** Wi-Fi with a setup page. |
| Bundled program | `app/firmware/` | The compiled ESP32 program the app offers on **1 Setup → Plant waterer program** (no Wi-Fi details inside). Rebuild with `bash tools/build_firmware.sh`. |
| Service | `waterer/service.py` | Finds the board (setup Wi-Fi, `plantwaterer.local`, then a scan of the network), polls it every 3 s (one retry before "not connected"), saves a reading each minute, checks every watering, sends the plan, raises alerts. |
| Device | `waterer/device.py` | Talks to the board over HTTP; also the simulator used by `--sim`. |
| Health model | `waterer/health.py` | Planter volume, plant-type suggestions, pump rate, the plant-score predictors, the ridge fit with bootstrap ranges, recommendations. |
| Drying model | `waterer/model.py` | How fast the pot dries, from temperature, humidity, season and soil level, for the "next watering" estimate. |
| Export | `waterer/export.py` | The Data tab's CSV download. |
| Wi-Fi switching | `waterer/hostwifi.py` | Moves the computer onto the setup Wi-Fi and back: NetworkManager (`nmcli`) on Linux, `networksetup` on macOS. |
| Background | `waterer/background.py` | Start at login: a systemd user service on Linux, a LaunchAgent on macOS. |
| Web app | `waterer/server.py`, `waterer/static/` | The dashboard: FastAPI on `localhost:8765`, plain HTML, CSS and JavaScript, Plotly charts. |
| Database | `~/.giga-waterer/waterer.db` | SQLite: readings, waterings, scores, calibrations, settings. |

## Uploading the program by USB

Only for the first upload of a new board, or to recover one. Everyday updates go over Wi-Fi (next section).

> **Safety:** never plug in USB while the 12 V adapter is plugged in. Unplug the adapter, move the red VIN wire from **8e** to **3e**, then plug in USB (USER_GUIDE.md, section 8). The pump can't run on USB.

With the board on USB, run this from the main folder:

```bash
bash app/upload-sketch.sh --esp32
```

It installs `arduino-cli`, the ESP32 board package and the DHT library the first time (a few minutes), asks for your Wi-Fi name and password, compiles, uploads, shows the board's messages, then starts the app already connected.

| Option | What it does |
|---|---|
| `--esp32` | ESP32 board (leave it out for a GIGA). |
| `--gift` | Leaves your Wi-Fi out of the program, and wipes the Wi-Fi saved on the board, so the new owner sets it up from a phone. |
| `--no-upload` | Skips the upload: just finds the board and connects the app. |
| `--wifi` | ESP32: upload over Wi-Fi instead of USB (needs one USB upload of esp32-1.4 or later first). |

**Stuck on "Connecting…"?** Hold the ESP32's **BOOT** button until the upload starts. **No port?** Try another cable: many are charge-only. On a Mac the port is `/dev/cu.usbserial-…` (or `cu.SLAB_USBtoUART` / `cu.wchusbserial…`); on Linux `/dev/ttyUSB0`.

**In the Arduino IDE instead:** install **esp32 by Espressif Systems** and the **DHT sensor library** by Adafruit, open `sketches/plant_watering_esp32`, choose board **ESP32 Dev Module**, and upload. With no `arduino_secrets.h` it starts in setup mode. To build your Wi-Fi in, copy `arduino_secrets.example.h` to `arduino_secrets.h` and fill it in; that file is in `.gitignore`, so it's never committed.

## Updating the app itself

**1 Setup → This app** (`waterer/updater.py`). The app compares `app/VERSION` with the same file on GitHub (`raw.githubusercontent.com/…/main/app/VERSION`, checked at most every 6 hours). **Bump `app/VERSION` (YYYY.MM.DD) in every commit that changes the app**: that's what makes the update show up.

Updating, in this order, so a failure part-way changes nothing:

1. **ZIP folder:** download the repository ZIP (`codeload.github.com`), check every name is safe and that it contains `app/waterer` and `app/VERSION`. **git clone:** `git fetch`, then read the new `requirements.txt`.
2. Save a copy of `~/.giga-waterer/waterer.db` with SQLite's backup (safe while it's in use) to `~/.giga-waterer/backups/` (last 5 kept), and copy the app folder, without `.venv`, to `~/.giga-waterer/app-before-update/`.
3. Install the new `requirements.txt` into `.venv` if it changed. If that fails, stop.
4. **ZIP:** copy the new files over the folder, each one swapped in whole; nothing is deleted, and `.venv`, `.git` and `arduino_secrets.h` are skipped. **git:** `git merge --ff-only @{u}`.
5. Restart in the same process (`os.execv`, same port and options, `--no-browser`). The page waits for the new version to answer, then reloads.

`~/.giga-waterer` (readings, waterings, scores, baselines, settings, the `models` table) is only ever read, for the backup. A private repository answers 404 to the ZIP and VERSION downloads, so updating a ZIP copy from the app needs the repository public; a git clone updates through git's own sign-in. For testing, `WATERER_UPDATE_SOURCE=http://host:port` serves `{source}/app/VERSION` and `{source}/archive.zip` instead.

## Updating the program over Wi-Fi

From the app: **1 Setup → Plant waterer program → Update the plant waterer**. It sends `app/firmware/plant_watering_esp32.bin` to the board (`POST /update`, with the app key), so nothing has to get in through the computer's firewall, on Linux or a Mac. The pump stops while it updates. If an update fails, the old program keeps running. Wi-Fi, key and watering settings stay on the board.

From a terminal, compiling the sketch in `sketches/` (with your `arduino_secrets.h`):

```bash
bash app/upload-sketch.sh --esp32 --wifi
```

After changing the ESP32 sketch, rebuild the file the app ships with: `bash tools/build_firmware.sh` (no Wi-Fi details go inside).

## The ESP32 board

- **Wiring:** soil sensor AOUT → **GPIO34**, DHT22 → **GPIO4**, L298N IN1 → **GPIO25**, IN2 → **GPIO26**, sensors on **3V3** and GND. The ESP32's **VIN comes from the L298N's 5V screw** (5V-enable jumper on), **never 12 V**, so the 12 V adapter alone runs everything. The build deck shows each wire.
- **Readings:** scaled to 0–1023. With the capacitive sensor on 3.3 V it reads about **640 in air** and **0 in water**. The first time the app sees an ESP32 it switches to these numbers (and Dry at 385) unless you've changed them.
- **Name:** `plantwaterer.local` on your Wi-Fi. The app does its own mDNS lookup, so it works on Linux without Avahi.
- **Wi-Fi:** 2.4 GHz only. Wi-Fi power saving is off (esp32-1.6), so it answers the app promptly.

## Safety built into the board

- **Hold to pump** sends a message every 250 ms while held. The board stops the pump 0.7 s after the last one, so a dropped connection or a closed tab can't leave it running. One hold lasts at most 60 s.
- **A timed run** is capped at 15 minutes (esp32-1.5 and later; 120 s on older programs).
- **Automatic watering is off** on a new or wiped board until the app sends a plan (esp32-1.6). The app's plan also starts Off.
- **It won't water above the max temperature**, and it **pauses** after the max tries in a row leave the soil dry: blue light flashing fast, and a Status item. **Resume watering** restarts it; it also resumes by itself when the soil gets wet. With the plan Off it never pauses (esp32-1.6).
- **Scheduled waterings** (esp32-1.5) wait while the sensor's watering or soaking is under way. The board remembers when it last watered, once it knows the time from the internet, so a power cut doesn't reset the schedule.

## The "soil didn't get wetter" alert

After every forward run of 3 s or more (except runs caught in a measuring jug), the app waits the **check time** (30 min by default), then compares the soil reading before and after. If it dropped by less than the bigger of the **smallest drop** (8 by default) and a quarter of what the model expects for that pump time, you get a Status item, a desktop pop-up (`notify-send` on Linux, Notification Center on macOS) and, if you allowed it, a browser notification.

## The models

- **Plant health (Model tab):** a ridge regression of your 1–5 scores on standardized predictors (waterings per week, mL per watering, water per litre of soil per week, soil volume, temperature, humidity, average soil moisture, moisture after watering, and time of year once records span 3 months). The strength is chosen by leave-one-out cross-validation, with 300 bootstrap refits for the ranges. It needs 5 scores. It finds associations, not proof.
- **Drying:** how fast the pot dries, for the next-watering estimate on Data. The time-of-year terms stay near zero until there's close to a year of data.

## Running in the background

**1 Setup → Run in the background** writes:

- **Linux:** `~/.config/systemd/user/plant-waterer.service` (a systemd user service).
- **macOS:** `~/Library/LaunchAgents/com.plantwaterer.app.plist`, with its log in `~/.giga-waterer/background.log`.

The background copy waits while a copy you started yourself holds the port, and takes over as soon as that one stops.

## Linux and macOS

The app is tested on Linux (Pop!_OS 22.04) and on Python 3.9 (macOS's own `python3`). The macOS-specific parts (`networksetup` for Wi-Fi switching, a LaunchAgent for background mode, `osascript` for notifications, the Local Network permission hint) are tested against stand-ins for the macOS commands, not yet on a real Mac. If something doesn't work on a Mac, the app falls back to by-hand steps: join **Plant-Waterer-Setup** in the Wi-Fi menu, or use a phone.

## Simulator

`bash run.sh --sim` runs a pretend plant waterer with 30 days of made-up history, in its own database (your real data is never touched). To test the "soil didn't get wetter" alert: **1 Setup → Data → Simulator: pretend the water container is empty**, then **Run** on the Pump tab; the alert appears about 30 seconds later.
