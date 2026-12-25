# Plant Waterer: the laptop app

A dashboard that runs on your laptop (**Linux or macOS**), talks to the plant waterer (the **ESP32** or the **GIGA** version) over your home Wi-Fi, and:

- **finds the plant waterer by itself** as soon as it starts, and walks you through putting a new one on your Wi-Fi
- records soil moisture, temperature and humidity (keeps at most 90 days, then deletes the oldest)
- draws live charts, history, and correlation plots between all of them
- fits a model of how fast the soil dries from temperature, humidity and time of year, refits it every few hours, and shows it as charts and an equation
- sets the watering: how long the soil may stay dry, then how long to pump
- has a **Hold to pump** button (pumps only while held) and a **direction** switch (forward / reverse)
- takes feedback ("water 20 % more", "water 10 % less often"), records whether each change worked, and feeds that into its recommendations
- **warns you if pumping doesn't make the soil wetter** (empty bag, tube out of the pot, pump not running), plus alerts if the plant waterer gives up after its maximum tries or goes offline

The plant waterer does the actual watering on its own. If the laptop is off or asleep, the plant still gets watered with the last settings the app sent.

## 1. Start it

The whole `app` folder is portable: copy it (or the downloaded zip) anywhere, on Linux or a Mac.

**Linux (Ubuntu, Pop!_OS, Debian):** once, `sudo apt install python3 python3-venv`. Then:

```bash
cd app
./run.sh
```

**macOS:** once, install Python 3 from https://www.python.org/downloads/ (or `brew install python`). Then either double-click **`Plant Waterer.command`** in the `app` folder (the first time: right-click it, **Open**, **Open**), or run `./run.sh` in Terminal.

The first start takes about a minute and needs internet: it makes a private Python environment in `app/.venv` (nothing is installed system-wide). Later starts are quick and work offline. If you copy the folder to another computer, it rebuilds `.venv` by itself.

`./run.sh --install-shortcut` adds a **Plant Waterer** icon to the Desktop (and the app menu on Linux). Starting it twice just opens the one already running. If port 8765 is busy, it uses the next free one.

## 2. Connect the plant waterer

Everyday use is just this: **plug in the plant waterer's 12 V adapter and start the app.** No USB cable, nothing to install on the board.

The browser opens on the dashboard. If the board isn't connected yet, a **Connect your plant waterer** card at the top shows where things stand:

- **It's already on your Wi-Fi:** nothing to do. The app finds it within a few seconds, first by name (`plantwaterer.local`, ESP32), then by scanning your network. The header pill says **ESP32 connected** (or **GIGA connected**).
- **It's new, or your Wi-Fi changed** (its blue light blinks slowly): click **Set up its Wi-Fi** on the card. The app puts this computer on the plant waterer's own Wi-Fi (**Plant-Waterer-Setup**) for a minute, so its internet pauses, and shows the networks the plant waterer can see. Pick your home Wi-Fi (the one ending in 2G, not 5G; the computer can stay on 5G), type the password this computer already uses for it, and press **Connect the plant waterer**. The app puts the computer back on its own Wi-Fi and finds the board within a minute. If the password was wrong, the board goes back to setup mode and the app says so. This works on Linux (NetworkManager) and macOS; elsewhere the card asks you to join Plant-Waterer-Setup (password `plantsetup`) in the Wi-Fi menu yourself, then shows the same form.
- **Or from a phone:** join Plant-Waterer-Setup on the phone; the setup page opens by itself (or go to **http://192.168.4.1** on an ESP32, **http://192.168.3.1** on a GIGA).

The Wi-Fi details are saved on the board and survive power cuts and new uploads; so do the watering settings the app sends, so it keeps watering the same way with the app closed. If it can't join (wrong password, new router), it goes back to setup mode by itself after about a minute. To move it to another network on purpose: **Settings → Move the board to a different Wi-Fi**.

**macOS:** the first time, macOS may ask whether Terminal (or Python) may "find devices on your local network". Choose **Allow**, or the app can't reach the plant waterer. (Changed your mind? System Settings → Privacy & Security → Local Network.)

Options: `./run.sh --sim` (try it with a simulated board and 30 days of made-up history, no hardware), `./run.sh --port 9000`, `./run.sh --no-browser`, `./run.sh --host 0.0.0.0` (lets your phone on the same Wi-Fi open the dashboard), `./run.sh --data /some/folder`.

Your data lives in `~/.giga-waterer/waterer.db` (SQLite). **Settings → Download all readings** gives a CSV. The simulator uses its own database, wiped on each start; your real data is never touched. To test the "soil didn't get wetter" alert in the simulator: **Settings → Simulator → Pretend the water bag is empty**, then press **Run**; about 30 seconds later the alert appears.

## 3. Uploading the sketch (USB, for testing)

**ESP32: get the power right before plugging in USB.** The board normally runs on the L298N's 5 V, so USB must not feed VIN at the same time:

1. Unplug the 12 V adapter.
2. Move the red VIN wire from **8e** to **3e**, an empty strip. The black stays on GND. (Red and black in one plug? Move the plug to 3e/4e and add a black jumper **4c → 9c** once, so the black still reaches GND.)
3. Plug in USB. The 12 V adapter can now go back in, to run the pump while you test.

When you're done testing: adapter out, USB out, VIN wire back to 8e, adapter in. From then on it runs on the 12 V adapter alone. The build deck's Step 13 shows this.

Plug the board into the laptop by USB and run one script. It installs the Arduino tools and libraries the first time, compiles, uploads, then connects the app:

```bash
bash app/setup-giga.sh --esp32     # ESP32 (add --gift to leave your Wi-Fi out)
bash app/setup-giga.sh             # GIGA
```

It asks for your Wi-Fi name and password and bakes them into the upload; with `--gift` it doesn't, and the board starts in setup mode (section 2). `--no-upload` skips the upload and just connects. Run it again after each change to the sketch: your calibration, settings and history stay in the app, and the app sends its settings to the freshly uploaded board by itself.

**Manually, in the Arduino IDE:** open `sketches/plant_watering_esp32` (board **ESP32 Dev Module**, core **esp32 by Espressif Systems**) or `sketches/plant_watering_wifi` (board **Arduino Giga R1**), install the **DHT sensor library** by Adafruit, and upload. With no `arduino_secrets.h` the board starts in setup mode; to bake Wi-Fi in instead, copy `arduino_secrets.example.h` to `arduino_secrets.h` and fill it in (that file is in `.gitignore`, so it's never committed). Both boards only join **2.4 GHz** networks.

### Updating over Wi-Fi (ESP32)

After one USB upload of sketch esp32-1.4 or later, new versions go over Wi-Fi while the board runs on the 12 V adapter alone, lid closed, VIN wire where it belongs. **From the app:** Settings → *Plant waterer program* shows the version on the board and the one that came with the app (`app/firmware/`); click **Update the plant waterer**. Or from a terminal, which compiles the sketch in `sketches/` (with your `arduino_secrets.h`):

```bash
bash app/setup-giga.sh --esp32 --wifi
```

Either way this computer sends the file to the board (`POST /update` on port 80), so nothing has to get in through its firewall, on Linux or a Mac. The script finds the board through the running app, then `plantwaterer.local`, then a network scan, and waits for the restart. The key is the app key (`plants` unless you changed it), so changing the key also protects updates. The pump stops while it updates; if an update fails, the old program keeps running. Your Wi-Fi, key and watering settings stay on the board.

After changing the ESP32 sketch, rebuild the file the app ships with: `bash tools/build_firmware.sh` (no Wi-Fi details go inside). A board on a sketch older than esp32-1.4 has only the older upload method, in which the board connects back to this computer: the script falls back to it, but a firewall blocks it, so do one USB upload instead. If a new version can't join Wi-Fi, recover it with one USB upload. You don't see the board's serial messages this way; the app's **Sensor test** panel shows the same live readings.

**Recommended:** in your router's settings, give the board a fixed address ("DHCP reservation"), so it never changes.

## Giving it as a gift

1. Run `bash app/setup-giga.sh --esp32 --wifi --gift` (ESP32 over Wi-Fi), or plug the board in by USB and leave out `--wifi` (`--gift` alone for a GIGA). It uploads a build with **no Wi-Fi details inside** (your password isn't given away) and wipes any Wi-Fi saved on the board (over USB, only if the app is running).
2. Print **`docs/gift-quickstart.html`** and put it in the box. It walks the new owner through the phone setup, starting the app, and the lights.
3. Give them the `giga-waterer` folder (USB stick or the zip). They run `./run.sh` in `giga-waterer/app`, and optionally `./run.sh --install-shortcut` for a Desktop icon (Ubuntu and Mac).

## Using an ESP32 instead of the GIGA

`sketches/plant_watering_esp32` answers the app exactly like the GIGA sketch, and the app treats both the same.

- Wiring: soil AOUT → **GPIO34**, DHT22 → **GPIO4**, L298N IN1 → **GPIO25**, IN2 → **GPIO26**, sensors on **3V3**/GND. Power the ESP32's **VIN from the L298N's 5V screw** (5V-enable jumper on), **never 12 V**, so the 12 V adapter alone runs everything. The ESP32 build deck (`decks/esp32-watering`) shows the wiring (Step 9) and the USB testing setup (Step 13).
- Upload and connect: `bash app/setup-giga.sh --esp32` over USB (add `--gift` for a gift build). This installs the "esp32 by Espressif Systems" core if needed. If the upload hangs at "Connecting…", hold the BOOT button. After that first USB upload, add `--wifi` to upload over Wi-Fi instead.
- Wi-Fi: the app's **Set up its Wi-Fi** button (section 2), or from a phone: join **Plant-Waterer-Setup** (password `plantsetup`); the setup page pops up by itself, or open **http://192.168.4.1**. Choose the 2.4 GHz network.
- Calibration: with the capacitive sensor on 3.3 V the ESP32 reads about **640 in air** and **0 in water** (0 in water is normal). The app switches to these numbers, and DRY 385, the first time it sees an ESP32, unless you've changed them. The DHT22 is calibrated at the factory: nothing to set.
- On your Wi-Fi the board is **plantwaterer.local**; the app looks for that name first (with its own mDNS lookup, so it works on Linux without Avahi), then scans.
- Readings are scaled to 0–1023, but re-check the in-air/in-water numbers with the Sensor test and record new baselines.

## Baselines, hand watering and the sensor test

- **Soil baselines** card: press **Soil is dry now** when the soil is dry; the app saves the average of the last minute of readings as your dry baseline and suggests a "Dry at" threshold (90 % of the way from wet to dry).
- **I just watered by hand** logs a watering (shown as a circle on the History chart, and used by the model so it doesn't mistake it for weather), then counts down **1 minute** so the water can soak down to the sensor before you press **Record wet reading now**.
- **Sensor test** panel: a live table, one row per second, of soil raw/average, moisture, temperature, humidity, state and Wi-Fi signal, laid out like the Arduino Serial Monitor (with Autoscroll, Clear and Copy). Above it, a check for each sensor: e.g. "Reads 0: the AOUT wire to A0 is loose" or "DHT22 not answering: check its DATA wire on D2".

## How the pieces fit

| Part | Where | What it does |
|---|---|---|
| Board sketch | `sketches/plant_watering_esp32` or `sketches/plant_watering_wifi` (GIGA) | Reads sensors, waters on its own, serves a small HTTP API on port 80; in setup mode, a Wi-Fi setup page and `/status` with the networks it can see |
| Service | `waterer/service.py` | Finds the board (mDNS name, network scan, or setup mode), polls it every 3 s, saves a reading each minute, checks every watering, refits the model |
| Model | `waterer/model.py` | Ridge regression of drying rate on temperature, humidity, season and soil level; pump response; learning from your feedback |
| Web app | `waterer/server.py`, `waterer/static/` | The dashboard |

### Safety on the board

- **Hold to pump** sends a message every 250 ms while held. The board stops the pump 0.7 s after the last one, so a dropped Wi-Fi connection or closed tab can't leave it running. One press can last at most 60 s.
- A timed run is capped at 120 s.
- Automatic watering won't run above the max temperature, and gives up after the max tries in a row (red LED and an alert). **Clear stop** resets it.

### The "soil didn't get wetter" alert

After every forward run of 3 s or more, the app waits the **check time** (default 30 min), then compares the soil reading before and after. If it dropped by less than the bigger of the **smallest drop** (default 8) and a quarter of what the model expects for that pump time, you get an alert in the dashboard, a desktop pop-up (`notify-send` on Linux, Notification Center on macOS) and, if you allowed it, a browser notification.

### Feedback and the model

- **Amount +x %** makes the pump time x % longer.
- **Frequency +x %** shortens the dry period. If that is already 0, it raises the "dry at" threshold toward wetter soil instead.
- After the judging period (default 7 days), each change is scored automatically by how much of the time the soil stayed between the wet target and the dry threshold. You can override that with **Worked** / **Didn't work**. Your verdicts count twice as much as the automatic ones.
- The recommendation (pump time, dry period) comes from the fitted drying rate, the measured pump response and what your feedback says you prefer. **Apply recommendation** sends it to the board, or turn on auto-apply in Settings.
- The time-of-year terms are held near zero until there is close to a year of data. With only 90 days kept, the model can't see a full year, so it learns the season slowly from refit to refit (each refit is saved in the model history chart).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `python3 -m venv` fails on Ubuntu | `sudo apt install python3-venv`, delete `app/.venv`, run again |
| Header says "offline" | Is the board on, and its blue light not blinking? (Blinking slowly = it needs Wi-Fi setup, section 2.) Laptop and board must be on the same network (not a guest network) |
| "wrong key" | The key in Settings must match `API_KEY` in `arduino_secrets.h` |
| Find my plant waterer finds nothing | Some routers block devices from seeing each other ("AP isolation"). Turn it off or type the address |
| No desktop pop-ups on Linux | `sudo apt install libnotify-bin` |
| Update over Wi-Fi fails | The board must be on and connected in the app. "Refused the key": the key in Settings must match the board's. "Too old to update from the app" (or "No response from device" from the script): the board runs a sketch older than esp32-1.4, which can only fetch updates by connecting back through this computer's firewall; do one USB upload (`bash app/setup-giga.sh --esp32`) and updates work from then on |
