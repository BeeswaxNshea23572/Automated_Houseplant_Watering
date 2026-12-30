# Plant Waterer: technical notes

For tinkerers: how the app and the board work, uploading the board's program by USB, and the safety built in. Everyday use is in **[USER_GUIDE.md](USER_GUIDE.md)**; installing is in **[INSTALL.md](INSTALL.md)**.

## How the pieces fit

| Part | Where | What it does |
|---|---|---|
| Board program (sketch) | `sketches/plant_watering_esp32` | Reads the sensors, waters on its own once a plan is saved (watering is off on a new board), and serves a small HTTP API on port 80 (`/status /events /config /hold /run /stop /reset /calib /wifi /update`, key in `k`). In setup mode it offers the **Plant-Waterer-Setup** Wi-Fi with a setup page. |
| Bundled program | `app/firmware/` | The compiled ESP32 program the app offers on **1 Setup → Plant waterer program** (no Wi-Fi details inside). Rebuild with `bash tools/build_firmware.sh`. |
| Service | `waterer/service.py` | Finds the board (setup Wi-Fi, `plantwaterer.local`, then a scan of the network), polls it every 3 s (one retry before "not connected"), saves a reading each minute, checks every watering, sends the plan, raises alerts. |
| Device | `waterer/device.py` | Talks to the board over HTTP; also the simulator used by `--sim`. |
| Health model | `waterer/health.py` | Planter volume, plant-type suggestions, pump rate, the plant-score predictors, the ridge fit with bootstrap ranges, recommendations. |
| Drying model | `waterer/model.py` | How fast the pot dries, from temperature, humidity, season and soil level, for the "next watering" estimate. |
| Export | `waterer/export.py` | The Dashboard's CSV download. |
| Wi-Fi switching | `waterer/hostwifi.py` | Moves the computer onto the setup Wi-Fi and back: NetworkManager (`nmcli`) on Linux, `networksetup` on macOS. |
| Background | `waterer/background.py`, `waterer/runlog.py` | Start at login: a systemd user service on Linux, a LaunchAgent on macOS; the self-check and the record of unexpected stops. |
| Desktop icon | `waterer/shortcut.py`, `open.sh` | The icon on the Desktop and in the apps menu, and what it runs. |
| Web app | `waterer/server.py`, `waterer/static/` | The dashboard: FastAPI on `localhost:8765`, plain HTML, CSS and JavaScript, Plotly charts. One column per tab; each section title has an icon from the SVG sprite at the top of `index.html`; the leaf panels are drawn by `leafBands()` in `app.js`, and each tab's climate scene (desert, Colorado, Mediterranean, rainforest, Pacific Northwest) by `climates.js`. It also sets `body[data-climate]` for the tab's tint, side plants and footer leaf shape. The desert's San Pedro blooms by the computer's date (opening on the 3rd, full on the 4th; `?day=N` previews). All of it is SVG made in code, and it holds still when the system asks for reduced motion. |
| Database | `~/.giga-waterer/waterer.db` | SQLite: readings, waterings, scores, calibrations, settings. (The folder keeps the name from the project's first version, so updates never have to move your data.) |

## Uploading the program by USB

Only for the first upload of a new board, or to recover one. Everyday updates go over Wi-Fi (next section).

> **Safety:** never plug in USB while the 12 V adapter is plugged in. Unplug the adapter, move the red VIN wire from **8e** to **3e**, then plug in USB (USER_GUIDE.md, section 8). The pump can't run on USB.

With the board on USB, run this from the main folder:

```bash
bash app/upload-sketch.sh
```

It installs `arduino-cli`, the ESP32 board package and the DHT library the first time (a few minutes), asks for your Wi-Fi name and password, compiles, uploads, shows the board's messages, then starts the app already connected.

| Option | What it does |
|---|---|
| `--gift` | Leaves your Wi-Fi out of the program, and wipes the board (everything but the calibration copy), so the new owner sets it up from a phone. |
| `--no-upload` | Skips the upload: just finds the board and connects the app. |
| `--wifi` | Upload over Wi-Fi instead of USB (needs one USB upload first). |

**Stuck on "Connecting…"?** Hold the ESP32's **BOOT** button until the upload starts. **No port?** Try another cable: many are charge-only. On a Mac the port is `/dev/cu.usbserial-…` (or `cu.SLAB_USBtoUART` / `cu.wchusbserial…`); on Linux `/dev/ttyUSB0`.

**In the Arduino IDE instead:** install **esp32 by Espressif Systems** and the **DHT sensor library** by Adafruit, open `sketches/plant_watering_esp32`, choose board **ESP32 Dev Module**, and upload. With no `arduino_secrets.h` it starts in setup mode. To build your Wi-Fi in, copy `arduino_secrets.example.h` to `arduino_secrets.h` and fill it in; that file is in `.gitignore`, so it's never committed.

## Updating the app itself

**1 Setup → This app** (`waterer/updater.py`). The app compares `app/VERSION` with the same file on GitHub's **main** branch. It asks GitHub's API for main's newest commit (`api.github.com/repos/…/commits/main`, at most a minute old), then reads `raw.githubusercontent.com/…/<commit>/app/VERSION`. Why: the branch address `…/main/app/VERSION` is cached for up to 5 minutes, so right after a push it can still give the old number. A commit's address never goes stale. If the API won't answer (offline, or its 60-an-hour limit), it falls back to the branch address. The ZIP update downloads that same commit's ZIP, and the model plugin is read the same way. **Bump `app/VERSION` (YYYY.MM.DD) in every commit that changes the app**: that's what makes the update show up.

**Automatic updates** (setting `auto_update`, on by default; the **Update automatically from GitHub** box): about 2 minutes after the app starts, then every 6 hours, `Service.auto_update_forever` first updates the model plugin (only the same plugin `id` with a higher version, and not one installed from a file), then the app. If the pump is running, a flow calibration is under way, a board command holds the lock, or the computer is on the setup Wi-Fi, it waits and tries again in 10 minutes. Never in the simulator. The page notices the new `app_version` in `/api/live` and reloads itself.

Updating, in this order, so a failure part-way changes nothing:

1. **ZIP folder:** download the repository ZIP (`codeload.github.com`), check every name is safe and that it contains `app/waterer` and `app/VERSION`. **git clone:** only on the `main` branch: `git fetch origin main`, then read the new `requirements.txt`.
2. Save a copy of `~/.giga-waterer/waterer.db` with SQLite's backup (safe while it's in use) to `~/.giga-waterer/backups/` (last 5 kept), and copy the app folder, without `.venv`, to `~/.giga-waterer/app-before-update/`.
3. Install the new `requirements.txt` into `.venv` if it changed. If that fails, stop.
4. **ZIP:** copy the new files over the folder, each one swapped in whole; nothing is deleted, and `.venv`, `.git` and `arduino_secrets.h` are skipped. **git:** `git merge --ff-only origin/main`.
5. Restart in the same process (`os.execv`, same port and options, `--no-browser`). The page waits for the new version to answer, then reloads.

`~/.giga-waterer` (readings, waterings, scores, baselines, settings, the `models` table) is only ever read, for the backup. A private repository answers 404 to the ZIP and VERSION downloads, so updating a ZIP copy from the app needs the repository public; a git clone updates through git's own sign-in. For testing, `WATERER_UPDATE_SOURCE=http://host:port` serves `{source}/app/VERSION` and `{source}/archive.zip` instead.

## The model plugin

The plant-health model (Model tab) is one Python file: `app/plugins/model/plant_health.py`, managed by `waterer/plugins.py`. The contract (what `fit()` and `recommend()` get and return) is at the top of that file; `app/plugins/README.md` covers making, checking and reviewing one.

- **Before use,** a plugin is read without running it (`ast`: a `PLUGIN` description with `api` 1, `fit`, `recommend`, `PREDICTORS`, `MIN_RESPONSES`; imports only from math, time, statistics, random, collections, itertools, functools, bisect, numpy; no `open`/`eval`/`exec`/`__import__` or double-underscore names), then tested on made-up data in a separate `python -I` process with a 90 s limit. These checks catch mistakes; they aren't a sandbox.
- **Installed plugins** go in `~/.giga-waterer/plugins/model/<id>-<version>.py`, with `state.json` naming the one in use and the one before it. A newer built-in version of the same plugin wins over an older installed one.
- **From GitHub:** `app/plugins/model/plant_health.py` on main (read, then tested, then used).
- **Sharing:** **Propose it on GitHub** opens `github.com/<repo>/new/main?filename=app/plugins/model/contrib/<id>-<version>.py` and copies the code to the clipboard (the code goes in the link itself only when the link stays under 7,500 characters). GitHub forks the repository if you can't write to it, and makes the pull request. **Save the model file** / **Install a model file** pass the `.py` file directly.

API: `GET /api/model/plugin`, `POST /api/model/plugin/check`, `/update`, `/back`, `/install` (`{"source": "..."}`), `GET /api/model/plugin/file`, `/api/model/plugin/propose`.

## Updating the program over Wi-Fi

From the app: **1 Setup → Plant waterer program → Update the plant waterer**. It sends `app/firmware/plant_watering_esp32.bin` to the board (`POST /update`, with the app key), so nothing has to get in through the computer's firewall, on Linux or a Mac. The pump stops while it updates. If an update fails, the old program keeps running. Wi-Fi, key and watering settings stay on the board.

From a terminal, compiling the sketch in `sketches/` (with your `arduino_secrets.h`):

```bash
bash app/upload-sketch.sh --wifi
```

After changing the ESP32 sketch, rebuild the file the app ships with: `bash tools/build_firmware.sh` (no Wi-Fi details go inside).

## The ESP32 board

- **Wiring:** soil sensor AOUT → **GPIO34**, DHT22 → **GPIO4**, L298N IN1 → **GPIO25**, IN2 → **GPIO26**, sensors on **3V3** and GND. The ESP32's **VIN comes from the L298N's 5V screw** (5V-enable jumper on), **never 12 V**, so the 12 V adapter alone runs everything. The build deck shows each wire.
- **Readings:** scaled to 0–1023. With the capacitive sensor on 3.3 V it reads about **640 in air** and **0 in water**. The first time the app sees an ESP32 it switches to these numbers (and Dry at 385) unless you've changed them.
- **Name:** `plantwaterer.local` on your Wi-Fi. The app does its own mDNS lookup, so it works on Linux without Avahi.
- **Wi-Fi:** 2.4 GHz only. Wi-Fi power saving is off (esp32-1.6), so it answers the app promptly.
- **Saved on the board** (flash, survives power cuts and program updates): the Wi-Fi name and password, the app key, the watering settings the app sent, when it last watered on a schedule, and a copy of the calibration (esp32-1.7). Only the last 16 pump runs and the current readings are in memory, lost when the power goes off; the app has already saved them.

## The calibration copy on the board

From board program **esp32-1.7**, the board keeps a copy of the app's calibration, so another computer (or whoever you give the plant waterer to) loads it instead of calibrating again. The board only stores it.

- **`/status`** includes `calib_ts`: when the copy was made (Unix seconds, from the app), 0 for none. Older programs leave it out, and the app then shows "Saved on this computer only" with a pointer to the update.
- **`GET /calib`** returns `{"calib_ts", "calib"}`. **`POST /calib?ts=...`** with a JSON body (at most 3000 bytes) replaces it. It's kept in the `waterer` Preferences namespace (`cal`, `calts`); wiping the Wi-Fi doesn't touch it.
- **What's in it** (`Service.calib_payload`): the soil settings (`air`, `water`, `wet_target`, `dry_soil`, `wet_soil`), the latest reading of each of the four baselines (with its time, spread, sample count, temperature and humidity), and the newest 20 pump-rate measurements. About 400–900 bytes.
- **The rule** (`Service.sync_calib`, on every status poll): the app keeps `calib_ts`, the time its own calibration last changed (recording a baseline, Dry or Watered soil, saving or deleting a pump measurement, or typing the numbers). If it's newer than the board's, the app sends its copy, replacing the board's. If the board's is newer (made from another computer), the app loads it: the numbers are replaced, and readings and pump measurements it doesn't have yet are added. Nothing recorded on the computer is deleted. Databases from before this version take their `calib_ts` from the newest calibration record. A failed copy is retried a minute later.

## Safety built into the board

- **Hold to pump** sends a message every 250 ms while held. The board stops the pump 0.7 s after the last one, so a dropped connection or a closed tab can't leave it running. One hold lasts at most 60 s.
- **A timed run** is capped at 15 minutes.
- **Automatic watering is off** on a new or wiped board until the app sends a plan (esp32-1.6). The app's plan also starts Off.
- **The wipe** (`/wifi?forget=1`, the app's **Wipe the plant waterer**) erases the board's whole settings area of the flash (`nvs_flash_erase`, after Wi-Fi is switched off) and writes back only the calibration copy (`cal`, `calts`), plus an empty Wi-Fi so it starts in setup mode and never falls back to the `arduino_secrets.h` details (esp32-1.8). Gone: the Wi-Fi name and password, the app key (back to the program's default), the watering settings and plan, and the last automatic watering. The status has `"wipe": 2` from 1.8; older programs forget only the Wi-Fi. From 1.8 the ESP32's Wi-Fi driver keeps no copy of the password of its own (`WiFi.persistent(false)`): the program's record is the only one. From esp32-2.1 it first erases the spare program slot (`esp_ota_get_next_update_partition`: Wi-Fi updates alternate between `app0` and `app1`, so the program before the last update is still there, possibly a USB build with `arduino_secrets.h` in it) and the `coredump` partition, 64 KB at a time; `/status` says `"wipe":3`. The running program can't erase itself, so `/status` also says `"baked":true` when it was built with Wi-Fi details in it; the app then asks for **Reinstall it** (the bundled build, which never has any) before the wipe.
- **Tidy-up once per program** (esp32-2.2): at the start of `setup()`, before Wi-Fi, if the `fwran` setting isn't this program's `FW`, the board erases the spare program slot and the `coredump` partition, then copies every entry of its `waterer` settings namespace (any type, via the NVS iterator), erases the whole NVS partition and writes them back, leaving out `tssid`/`tpass` unless a Wi-Fi change is pending, and sets `fwran`. That drops the Wi-Fi driver's own `nvs.net80211` copy (written before 1.8), other namespaces (`phy` RF calibration is redone by itself), and old values NVS still held as deleted entries. If any entry can't be copied it erases nothing in NVS. `/status` says `"tidy":1`; a trial's `tssid`/`tpass` are now also removed as soon as they're read. The wipe sets `fwran` too.
- **Programs with Wi-Fi details built in** (`maybe_unbake`): when `/status` says `"baked":true`, the app puts its bundled program on by itself (`update_firmware`), once per board start (`unbake_tried` = `fw@boot`), if the board's version isn't newer than the bundled one (someone's own build is left alone) and it isn't pumping. `/api/live` has `unbaking` while it runs; the new program's tidy-up then erases the old one from the spare slot.
- **Clear this computer's data** (`POST /api/clear_local`) empties every table in the app's database and resets the settings to defaults, keeping only `device_host`, `api_key`, `auto_find` and `auto_update` (plus the bookkeeping keys `boot`, `plan_default_off`, `auto_update_last`). It also forgets the saved Wi-Fi passwords. It records the board's current watering number (`seq_floor`) so the pump runs the board still remembers aren't imported again. With the local calibration date at 0, the next status loads the board's calibration copy (soil numbers, baselines and pump measurements).
- **Readings kept on the board** (esp32-2.0): every 5 minutes (from a minute after power-on) the board notes soil, temperature, humidity, state and pumping in a 1152-entry ring in RAM (4 days, about 14 KB). `/status` has `rd_seq`, the newest one's number; `/log?since=N&n=M` returns up to 120 after N as `[number, seconds ago, soil, temp, hum, state, pumping]` ("seconds ago" is counted on the board, so it needs neither the board's clock nor its boot time). On each poll where `rd_seq` is past `rd_floor` (a setting: `{boot, seq}`), the app fetches the new ones (`fill_from_board`) and keeps only those with no reading of its own within max(150 s, `store_every_s`), so they fill the times it wasn't recording and nothing else. Clear this computer's data moves `rd_floor` to the board's `rd_seq` so cleared readings don't come back. After a failed fetch it waits a minute. A restart (an update, the wipe, a power cut) empties the ring.
- **Gaps on the History chart:** any stretch longer than max(15 min, 3 × the median spacing) with no reading gets an empty point (so the line breaks), a shaded band and, if it's wide enough, a *no readings* label whose hover says why.
- **Changing the key** (esp32-1.9): `/key?new=…`, sent with the current key, saves a new key (4–32 of `A-Z a-z 0-9 . - _`) and uses it at once for the app's requests and Wi-Fi uploads; `/status` has `"keyset":1`. The app (`POST /api/key`) changes the board first, then its own copy; if the answer is lost it asks the board with the new key before deciding. The wipe sets the key back to the default, and the app hands its own key over again at setup.
- **Saved Wi-Fi passwords** (`waterer/secretstore.py`): after Connect hands a password over, the app holds it in memory until the board is seen on that network, then keeps it in the macOS Keychain (`security`), the Linux login keyring (`secret-tool`, the password on stdin) or, failing those, `wifi_saved.json` in the data folder (mode 600). `/api/live` lists only the network names (`wifi_saved`), never a password. An empty password box for a saved name uses the saved one.
- **It won't water above the max temperature**, and it **pauses** after the max tries in a row leave the soil dry: blue light flashing fast, and a Status item. **Resume watering** restarts it; it also resumes by itself when the soil gets wet. With the plan Off it never pauses (esp32-1.6).
- **Scheduled waterings** wait while the sensor's watering or soaking is under way. The board remembers when it last watered, once it knows the time from the internet, so a power cut doesn't reset the schedule.

## Alerts

`alerts` table (`waterer/db.py`): **one open alert per kind**. When a kind that's already showing is raised again, that row gets `count + 1`, `last_ts` and the newest title and message, and a hidden row (`acked = 2`) keeps the pump run's `ref` so the same run is never raised twice. A desktop notification is sent only for a new alert. **Dismiss** sets `acked = 1`; the next time it happens, it's a new alert. Databases from older versions get the two columns, and their open repeats are merged into the first one, the first time the new version opens them.

## The "soil didn't get wetter" alert

After every forward run of 3 s or more (except runs caught in a measuring jug), the app waits the **check time** (30 min by default), then compares the soil reading before and after. If it dropped by less than the bigger of the **smallest drop** (8 by default) and a quarter of what the model expects for that pump time, you get a Status item, a desktop pop-up (`notify-send` on Linux, Notification Center on macOS) and, if you allowed it, a browser notification.

## The models

- **Plant health (Model tab):** a ridge regression of your 1–5 scores on standardized predictors (waterings per week, mL per watering, water per litre of soil per week, soil volume, temperature, humidity, average soil moisture, moisture after watering, and time of year once records span 3 months). The strength is chosen by leave-one-out cross-validation, with 300 bootstrap refits for the ranges. It needs 5 scores. It finds associations, not proof.
- **Drying:** how fast the pot dries, for the next-watering estimate on the Dashboard. The time-of-year terms stay near zero until there's close to a year of data.

## Running in the background

**1 Setup → Run in the background** writes:

- **Linux:** `~/.config/systemd/user/plant-waterer.service` (a systemd user service: `Restart=always`, `RestartSec=5`, `StartLimitIntervalSec=0`, so systemd never gives up). It also turns on systemd's *linger* for the user (`loginctl --no-ask-password enable-linger`), so the service keeps running after logout and starts at boot; `~/.config/systemd/user/plant-waterer.linger` records that the app turned it on, so turning the background copy off turns linger off again, and a background copy set up by an older version turns it on once at start (not again if someone turned it off). Where polkit wants an administrator, Setup shows the command and a **Keep it running after I log out** button (`POST /api/background/linger`).
- **macOS:** `~/Library/LaunchAgents/com.plantwaterer.app.plist` (`KeepAlive`), with anything it prints before logging starts in `~/.giga-waterer/background-crash.log`.

- **Always port 8765.** The background copy waits while another copy of this app holds 8765 (one you started yourself), and takes over as soon as that one stops. If a different program holds 8765, it uses the next free port. An older version's unit with another port is rewritten when the new version starts, and on Linux systemd moves it to 8765.
- **Self-check** (`waterer/runlog.py`). systemd and launchd only restart a program that exits, not one that hangs. So the background copy asks itself for `/api/ping` every minute; after 3 missed answers in a row (about 4 minutes) it writes a stack dump of every thread to the log and exits with code 3, and is started again. A computer that was asleep resets the count.
- **`~/.giga-waterer/run.json`:** when this background run started, when it last answered, and whether it stopped cleanly. SIGTERM (log-out, shutdown, turning it off) and an update restart count as clean. A run that didn't stop cleanly is shown under **Run in the background** for 14 days, with its reason if known.
- **`~/.giga-waterer/app.log`:** everything the app logs, from every copy (about 3 MB kept: `app.log`, `.1`, `.2`). On Linux the background copy's log also goes to the journal: `journalctl --user -u plant-waterer`.

## The Desktop icon

**1 Setup → Desktop icon** (`waterer/shortcut.py`, or `run.sh --install-shortcut` / `--remove-shortcut`):

- **Linux:** `~/.local/share/applications/plant-waterer.desktop` and the same file in the Desktop folder (`xdg-user-dir DESKTOP`), marked executable and trusted (`gio`). Its icon is `waterer/static/app-icon-256.png`.
- **macOS:** `~/Applications/Plant Waterer.app` (an `Info.plist`, a shell script, `app-icon.icns` as `icon.icns`; `LSUIElement`, so no Dock icon) and a symlink to it on the Desktop. It's made on the computer, so Gatekeeper doesn't stop it.

Both run `app/open.sh`, which runs `python -m waterer --open` (or `run.sh --open` if the libraries aren't set up yet). `--open`, and plain `run.sh` too, looks for a copy of this app on ports 8765-8784 (`GET /api/ping`):

1. **A copy is running:** open it. If it's the background copy and it runs an older version or another app folder, the unit is pointed at this folder and the background copy restarted first.
2. **Nothing answers, background is on:** restart the background copy (`systemctl --user restart` / `launchctl kickstart -k`) and open it when it answers.
3. **Otherwise:** `--open` starts a copy with no terminal (`--here`, a new session) and opens it; `run.sh` starts it in the terminal as before. **Quit** (top right of every page, `POST /api/app/quit`) stops the app: this copy exits, and if a background copy is set up it is stopped too, without being turned off (`systemctl --user --no-block stop`, or `launchctl bootout` on a Mac, since `KeepAlive` would restart a killed one). It starts again from the icon, and by itself after a restart (Linux) or at the next login (Mac).

The icon records its app folder (`X-Plant-Waterer-Folder=`); a copy started from another folder rewrites it.

## Linux and macOS

The app is tested on Linux (Pop!_OS 22.04) and on Python 3.9 (macOS's own `python3`). The macOS-specific parts (`networksetup` for Wi-Fi switching, a LaunchAgent for background mode, `osascript` for notifications, the Local Network permission hint) are tested against stand-ins for the macOS commands, not yet on a real Mac. If something doesn't work on a Mac, the app falls back to by-hand steps: join **Plant-Waterer-Setup** in the Wi-Fi menu, or use a phone.

## Simulator

`bash run.sh --sim` runs a pretend plant waterer with 30 days of made-up history, in its own database (your real data is never touched). To test the "soil didn't get wetter" alert: **1 Setup → Data → Simulator: pretend the water container is empty**, then **Water now** on 3 Pump; the alert appears about 30 seconds later.
