# GIGA Waterer: the laptop app

A dashboard that runs on your laptop (Ubuntu or macOS), talks to the GIGA over your home Wi-Fi, and:

- records soil moisture, temperature and humidity (keeps at most 90 days, then deletes the oldest)
- draws live charts, history, and correlation plots between all of them
- fits a model of how fast the soil dries from temperature, humidity and time of year, refits it every few hours, and shows it as charts and an equation
- sets the watering: how long the soil may stay dry, then how long to pump
- has a **Hold to pump** button (pumps only while held) and a **direction** switch (forward / reverse)
- takes feedback ("water 20 % more", "water 10 % less often"), records whether each change worked, and feeds that into its recommendations
- **warns you if pumping doesn't make the soil wetter** (empty bag, tube out of the pot, pump not running), plus alerts if the GIGA gives up after its maximum tries or goes offline

The GIGA does the actual watering on its own. If the laptop is off or asleep, the plant still gets watered with the last settings the app sent.

## 1. Try it without hardware

```bash
cd app
./run.sh --sim
```

The browser opens on http://localhost:8765 with a simulated GIGA and 30 days of made-up history, running 60× faster than real time. To test the "soil didn't get wetter" alert: **Settings → Simulator → Pretend the water bag is empty**, then press **Run**. About 30 seconds later (30 simulated minutes) the alert appears.

The simulator uses its own database, which it wipes on each start. Your real data is never touched.

## 2. Install

**Ubuntu / Pop!_OS**

```bash
sudo apt install python3 python3-venv
```

**macOS:** Python 3.10 or newer from python.org or `brew install python`.

The first `./run.sh` creates `app/.venv` and installs FastAPI, numpy and Plotly into it. Nothing is installed system-wide.

## 3. Put the GIGA on your Wi-Fi

**From your phone (no code editing):** upload the sketch once with `bash app/setup-giga.sh --gift` (or plain Arduino IDE upload with no `arduino_secrets.h`). With no Wi-Fi saved, the GIGA makes its own network:

1. About a minute after power-on the **blue light blinks**.
2. Join the Wi-Fi **Plant-Waterer-Setup** (password `plantsetup`) from a phone or laptop.
3. Open **http://192.168.3.1**, pick your home Wi-Fi (2.4 GHz, not the one ending in 5G), type its password, press **Save and connect**.
4. The GIGA saves it in its flash memory (it survives power cuts and re-uploads), restarts, and joins. The app finds it by itself.

If it can't join (wrong password, new router), it goes back into setup mode after about a minute. To move it to another network on purpose: app **Settings → Move the GIGA to a different Wi-Fi**.

**From this laptop by USB (bakes your Wi-Fi into the sketch):**

**Easiest:** plug the GIGA into the laptop by USB and run one script. It asks for your Wi-Fi name and password, uploads the sketch, finds the GIGA's address, tests it over Wi-Fi, and opens the dashboard already connected:

```bash
bash app/setup-giga.sh
```

(`bash app/setup-giga.sh --no-upload` skips the upload and just connects.) The manual steps are below if you prefer.


1. In `sketches/plant_watering_wifi/`, copy `arduino_secrets.example.h` to `arduino_secrets.h`.
2. Fill in your Wi-Fi name, password, and a key of your choice (`API_KEY`). That file is in `.gitignore`, so it is never committed.
   The GIGA only joins **2.4 GHz** networks.
3. Open `plant_watering_wifi.ino` in the Arduino IDE (board **Arduino Giga R1**, library **DHT sensor library** by Adafruit) and upload it.
4. Open the Serial Monitor at 115200. It prints `Connected. Open the app and use this address: 192.168.x.y`.
5. **Recommended:** in your router's settings, give the GIGA a fixed address (often called "DHCP reservation" or "static lease") so the address never changes.

The wiring is the same as the build deck. The Wi-Fi sketch replaces `plant_watering.ino`.

## 4. Connect the app

```bash
cd app
./run.sh
```

Open **Settings**, enter the GIGA's address and your `API_KEY` (or press **Find my GIGA** to scan your network), and enter your soil calibration (in air / in water). Press **Save**. The header pill turns green when it's connected.

Options: `./run.sh --port 9000`, `./run.sh --no-browser`, `./run.sh --host 0.0.0.0` (lets your phone on the same Wi-Fi open the dashboard), `./run.sh --data /some/folder`.

Your data lives in `~/.giga-waterer/waterer.db` (SQLite). **Settings → Download all readings** gives a CSV.

## Giving it as a gift

1. Plug the GIGA into your laptop and run `bash app/setup-giga.sh --gift`. It uploads a build with **no Wi-Fi details inside** (your password isn't given away) and, if the app is running, wipes any Wi-Fi saved on the GIGA.
2. Print **`docs/gift-quickstart.html`** and put it in the box. It walks the new owner through the phone setup, starting the app, and the lights.
3. Give them the `giga-waterer` folder (USB stick or the zip). They run `./run.sh` in `giga-waterer/app`, and optionally `./run.sh --install-shortcut` for a Desktop icon (Ubuntu and Mac).

## Using an ESP32 instead of the GIGA

`sketches/plant_watering_esp32` answers the app exactly like the GIGA sketch, so nothing in the app changes.

- Wiring: soil AOUT → **GPIO34**, DHT22 → **GPIO4**, L298N IN1 → **GPIO25**, IN2 → **GPIO26**, sensors on **3V3**/GND. Power the ESP32's **VIN from the L298N's 5V screw** (5V-enable jumper on) — **never 12 V**. Slides 37–40 of the build deck show it.
- Upload and connect: `bash app/setup-giga.sh --esp32` (add `--gift` for a gift build). This installs the "esp32 by Espressif Systems" core if needed. If the upload hangs at "Connecting…", hold the BOOT button.
- Wi-Fi from a phone: join **Plant-Waterer-Setup** (password `plantsetup`); the setup page pops up by itself, or open **http://192.168.4.1**. Choose the 2.4 GHz network.
- On your Wi-Fi the board is **plantwaterer.local**; the app looks for that name first, then scans.
- Readings are scaled to 0–1023, but re-check the in-air/in-water numbers with the Sensor test and record new baselines.

## Baselines, hand watering and the sensor test

- **Soil baselines** card: press **Soil is dry now** when the soil is dry; the app saves the average of the last minute of readings as your dry baseline and suggests a "Dry at" threshold (90 % of the way from wet to dry).
- **I just watered by hand** logs a watering (shown as a circle on the History chart, and used by the model so it doesn't mistake it for weather), then counts down **1 minute** so the water can soak down to the sensor before you press **Record wet reading now**.
- **Sensor test** panel: a live table, one row per second, of soil raw/average, moisture, temperature, humidity, state and Wi-Fi signal, laid out like the Arduino Serial Monitor (with Autoscroll, Clear and Copy). Above it, a check for each sensor: e.g. "Reads 0: the AOUT wire to A0 is loose" or "DHT22 not answering: check its DATA wire on D2".

## How the pieces fit

| Part | Where | What it does |
|---|---|---|
| GIGA sketch | `sketches/plant_watering_wifi` | Reads sensors, waters on its own, serves a small HTTP API on port 80 |
| Service | `waterer/service.py` | Polls the GIGA every 3 s, saves a reading each minute, checks every watering, refits the model |
| Model | `waterer/model.py` | Ridge regression of drying rate on temperature, humidity, season and soil level; pump response; learning from your feedback |
| Web app | `waterer/server.py`, `waterer/static/` | The dashboard |

### Safety on the GIGA

- **Hold to pump** sends a message every 250 ms while held. The GIGA stops the pump 0.7 s after the last one, so a dropped Wi-Fi connection or closed tab can't leave it running. One press can last at most 60 s.
- A timed run is capped at 120 s.
- Automatic watering won't run above the max temperature, and gives up after the max tries in a row (red LED and an alert). **Clear stop** resets it.

### The "soil didn't get wetter" alert

After every forward run of 3 s or more, the app waits the **check time** (default 30 min), then compares the soil reading before and after. If it dropped by less than the bigger of the **smallest drop** (default 8) and a quarter of what the model expects for that pump time, you get an alert in the dashboard, a desktop pop-up (`notify-send` on Linux, Notification Center on macOS) and, if you allowed it, a browser notification.

### Feedback and the model

- **Amount +x %** makes the pump time x % longer.
- **Frequency +x %** shortens the dry period. If that is already 0, it raises the "dry at" threshold toward wetter soil instead.
- After the judging period (default 7 days), each change is scored automatically by how much of the time the soil stayed between the wet target and the dry threshold. You can override that with **Worked** / **Didn't work**. Your verdicts count twice as much as the automatic ones.
- The recommendation (pump time, dry period) comes from the fitted drying rate, the measured pump response and what your feedback says you prefer. **Apply recommendation** sends it to the GIGA, or turn on auto-apply in Settings.
- The time-of-year terms are held near zero until there is close to a year of data. With only 90 days kept, the model can't see a full year, so it learns the season slowly from refit to refit (each refit is saved in the model history chart).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `python3 -m venv` fails on Ubuntu | `sudo apt install python3-venv`, delete `app/.venv`, run again |
| Header says "offline" | Check the GIGA's Serial Monitor for its address. Laptop and GIGA must be on the same network (not a guest network) |
| "wrong key" | The key in Settings must match `API_KEY` in `arduino_secrets.h` |
| Find my GIGA finds nothing | Some routers block devices from seeing each other ("AP isolation"). Turn it off or type the address |
| No desktop pop-ups on Linux | `sudo apt install libnotify-bin` |
