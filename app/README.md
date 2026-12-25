# Plant Waterer: the laptop app

A dashboard that runs on your laptop (**Linux or macOS**), talks to the plant waterer (the **ESP32** or the **GIGA** version) over your home Wi-Fi, and:

- **finds the plant waterer by itself** as soon as it starts, and walks you through putting a new one on your Wi-Fi
- walks you through **calibrating the soil sensor** in four steps: in water, in dry soil, clean and dry, in watered soil
- has **Hold forward** and **Hold backward** pump buttons (the pump runs only while held) and a **pump rate** (this kit's measured 200 mL in 140 s = 85.7 mL/min, 1 L in 11 min 40 s, until you type in or measure your own), so you can water by the millilitre and every pump time shows its mL
- works out your **planter's soil volume** from its inside diameter and depth, and suggests how much and how often to water for several kinds of plant (succulents, snake plant, leafy houseplants, moisture lovers, herbs)
- waters **only when you tell it** until you choose a plan: then **on a schedule (every N days), when the soil sensor says it's dry, or both** (schedule needs sketch esp32-1.5)
- records **how the plant is doing** (a 1–5 score) and learns which watering, temperature, humidity and soil conditions go with a healthy plant, with recommendations and charts to explore it
- records soil moisture, temperature and humidity (keeps at most 90 days, then deletes the oldest); responses, calibrations and baselines are kept for good
- shows a **Status** box on Home with anything that needs you (lost connection, paused watering, a watering that didn't wet the soil, a score that's due), each written as what to do, then why, with a button to fix it; **Reconnect** and a step-by-step **Check the Wi-Fi** for when it drops off
- can **run in the background**, starting when you log in, with no window open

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

The browser opens on the dashboard. If the board isn't connected yet, the app opens on its **Setup** tab, where the **Connect** box lists what to do, in order:

- **It's already on your Wi-Fi:** nothing to do. The app finds it within a few seconds, first by name (`plantwaterer.local`, ESP32), then by scanning your network. The header pill says **ESP32 connected** (or **GIGA connected**).
- **It's new, or your Wi-Fi changed** (its blue light blinks slowly): click **Set up its Wi-Fi**. The app puts this computer on the plant waterer's own Wi-Fi (**Plant-Waterer-Setup**) for a minute, so its internet pauses, and shows the networks the plant waterer can see. Pick your home Wi-Fi (the one ending in 2G, not 5G; the computer can stay on 5G), type the password this computer already uses for it, and press **Connect the plant waterer**. The app puts the computer back on its own Wi-Fi and finds the board within a minute. If the password was wrong, the board goes back to setup mode and the app says so. This works on Linux (NetworkManager) and macOS; elsewhere the box asks you to join Plant-Waterer-Setup (password `plantsetup`) in the Wi-Fi menu yourself, then shows the same form.
- **Or from a phone:** join Plant-Waterer-Setup on the phone; the setup page opens by itself (or go to **http://192.168.4.1** on an ESP32, **http://192.168.3.1** on a GIGA).

The Wi-Fi details are saved on the board and survive power cuts and new uploads; so do the watering settings the app sends, so it keeps watering the same way with the app closed. If it can't join (wrong password, new router), it goes back to setup mode by itself after about a minute. To move it to another network on purpose, or after your Wi-Fi password changed: **Setup → Connect → Move it to a different Wi-Fi**, type the network and password, **Send to the plant waterer**. A board on esp32-1.5 or later tries the new network and, if it can't join within about 40 seconds, goes back to the old one by itself; the app tells you which happened.

**If it drops off:** after one quick retry (so a single slow answer doesn't count), the header and Status say **Not connected** within a few seconds, and the readings grey out (they're from before it dropped off). Click **Reconnect** (a fresh connection; it also finds the board if the router gave it a new address). Still not? **Check the Wi-Fi** tests each link in turn (this computer's network, the saved address, `plantwaterer.local`, a scan of the whole network, setup mode, signal strength) and says what to do for each red line.

**macOS:** the first time, macOS may ask whether Terminal (or Python) may "find devices on your local network". Choose **Allow**, or the app can't reach the plant waterer. (Changed your mind? System Settings → Privacy & Security → Local Network.)

Options: `./run.sh --sim` (try it with a simulated board and 30 days of made-up history, no hardware), `./run.sh --port 9000`, `./run.sh --no-browser`, `./run.sh --host 0.0.0.0` (lets your phone on the same Wi-Fi open the dashboard), `./run.sh --data /some/folder`.

Your data lives in `~/.giga-waterer/waterer.db` (SQLite). **Setup → Data → Download all readings** gives a CSV. The simulator uses its own database, wiped on each start; your real data is never touched. To test the "soil didn't get wetter" alert in the simulator: **Setup → Data → Simulator: pretend the water bag is empty**, then press **Run** on the Pump tab; about 30 seconds later the alert appears.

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

After one USB upload of sketch esp32-1.4 or later, new versions go over Wi-Fi while the board runs on the 12 V adapter alone, lid closed, VIN wire where it belongs. **From the app:** Setup → *Plant waterer program* shows the version on the board and the one that came with the app (`app/firmware/`); click **Update the plant waterer**. Or from a terminal, which compiles the sketch in `sketches/` (with your `arduino_secrets.h`):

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

## The tabs

Every box says what to do first, then **Why**. The numbered tabs are the one-time setup, in order.

**Home:**

- **Instructions:** **Setup, one time** (Wi-Fi, sensor calibration, pump calibration, planter and plan), each ticked when done; and **Regularly**: score the plant at most once every 2 days, at least once every 2 weeks, and whenever a change is clear (with the date the next score is due); check the water bag about once a week; read Status.
- **Status:** connected or not (and when the last reading came in), and every problem with a fix button: **Reconnect** / **Check the Wi-Fi** when it's unreachable, **Resume watering** (or **Set the plan to Off**) when watering is paused, **Dismiss** for the rest. "All good" when there's nothing to do.
- **How does the plant look today?** 1 Poor, 2 Struggling, 3 OK, 4 Good, 5 Thriving, with a note. Each score saves the watering and conditions of the 2 weeks before it. Scoring again within 2 days asks first. A reminder comes after 14 days without one (Setup → Notifications).
- **Planter:** inside diameter and soil depth in cm give the soil volume (π × (d ÷ 2)² × depth, in litres), or type the litres.
- **Watering plan:** starts **Off** at 0 mL, so it waters only when you tell it. Choose on a schedule (every N days), when the soil sensor says it's dry, or both; and how much (mL, once the pump is calibrated, otherwise a pump time). Once the planter size is in, a table suggests an amount and how often for each kind of plant (share of the soil volume per watering: succulents and cacti 15 % every 14 days; snake plant, ZZ 15 % every 10 days; most leafy houseplants 20 % every 7 days; moisture lovers 10 % every 3 days; herbs 12 % every 3 days). **Use it** fills it in; **Save plan** sends it. Rules of thumb for a pot with a drainage hole: adjust from how the plant does. **More watering settings** has the sensor thresholds and limits.

**Data:** the latest readings (greyed when they're old), **Water now** (the amount you type, once), **I just watered it** (logs a hand watering, with the amount if you know it), and the history (1 h, 24 h, 7, 30 or 90 days): moisture, temperature and humidity in separate panels on one time axis, with each watering marked. The moisture axis is **0–100 %** by default; **Scale to max** stretches it from the lowest to the highest reading in the time range, to see small changes (the readings don't change). The 1 h view shows a reading every few seconds and moves along by itself.

**1 Setup:** **Connect** (the steps for a new board or changed Wi-Fi, **Reconnect**, **Check the Wi-Fi**; folded away: move it to a different Wi-Fi, address and key, wipe its Wi-Fi), **notifications** on or off with the reminder and alert timings, **run in the background**, updating the plant waterer's program, and data settings with the CSV download.

**2 Calibrate:** four steps, in order, with **Back** and **Next**. Each **Record** averages 10 seconds of readings and saves the temperature and humidity with it.

1. **In water:** the sensor in a glass of water, up to the line on its side.
2. **Dry soil:** wiped, then in dry soil from this plant.
3. **Clean and dry:** wiped clean, held in the air.
4. **Watered soil:** back in the pot; water it (**Water it now** pumps the amount you type, or **I watered by hand**), wait the 1-minute countdown, then record. Record this after other waterings too: it varies with the watering, temperature and humidity, and the health model uses it as a predictor.

Below: your four numbers (and a suggested **Dry at**: click **Use it**), every reading you've recorded, the numbers by hand, and **Check the wiring** (a live table like the Arduino Serial Monitor, with a check for each sensor). The DHT22 is calibrated at the factory: nothing to set.

**3 Pump:**

- **Hold: forward** waters, **Hold: backward** pulls water back into the bag. Each runs only while held (mouse, touch or Space/Enter), up to 60 s, and shows the seconds (and mL once calibrated). After a forward hold you can type how much came out to save it as a calibration.
- **Run** for a number of seconds, or **Pump** a number of mL; **Stop the pump**.
- **Pump rate:** shows mL/min and how long 1 L takes. Until you save your own it uses this kit's (200 mL in 140 s at full speed). **Type in a measurement** (mL and seconds) if you timed it yourself, or measure it in the app: prime the tube, put its end in a measuring jug, pick a mark (say 100 mL), **Start**, then **Reached 100 mL** when the water gets there. Several runs of different volumes give a better rate; the app warns if they disagree by more than 15 %, or if the pump speed changed since. These runs are not counted as waterings.

**Model:** what goes with a healthy plant, from your scores (needs 5).

- **Recommendations:** what to set up next; a watering to try, chosen only from combinations close to ones you've recorded (**Use this plan** sets it); and rules of thumb (soil staying very wet or dry, dry air, big waterings for the pot). Each says what to do, then why.
- **Predictors:** waterings per week, water per watering (mL), water per litre of soil per week, soil volume, temperature, humidity, average soil moisture, moisture after watering, and time of year (once records span 3 months). The table shows each one's value over the last 14 days, its effect on the score (per typical step, with the range 80 % of refits land in), and the correlation.
- **Charts:** health over time with water per day below it; effects (dots with ranges, *helps* in blue and *hurts* in red); a **health map** (any two predictors, the model's prediction as shading and your records as dots, darker = healthier); a **what-if** curve for one predictor with its 80 % band; a **scatterplot matrix** of up to four predictors; and **parallel coordinates** (drag along an axis to pick out, say, only the healthy records). Plus a table of every record, where a mistaken one can be deleted.
- The fit is a ridge regression on standardized predictors, its strength chosen by leave-one-out cross-validation, with 300 bootstrap refits for the ranges. The fit strength ("none yet", weak, moderate, strong) is how well it predicts records it didn't see. It finds associations, not proof: change one thing at a time for a couple of weeks and keep scoring.

## Running in the background

**Setup → Run in the background** makes the app start when you log in and keep running with no terminal or browser window: it keeps logging, sends notifications and learns. Open it any time at **http://localhost:8765** (bookmark it). Untick it to stop.

- **Linux:** a systemd user service, `~/.config/systemd/user/plant-waterer.service`.
- **macOS:** a LaunchAgent, `~/Library/LaunchAgents/com.plantwaterer.app.plist` (log in `~/.giga-waterer/background.log`).

The background copy waits while a copy you started yourself is running, and takes over as soon as it stops (close the terminal, or click **Hand over to the background copy now**). The plant waterer waters by itself either way.

## How the pieces fit

| Part | Where | What it does |
|---|---|---|
| Board sketch | `sketches/plant_watering_esp32` or `sketches/plant_watering_wifi` (GIGA) | Reads sensors, waters on its own, serves a small HTTP API on port 80; in setup mode, a Wi-Fi setup page and `/status` with the networks it can see |
| Service | `waterer/service.py` | Finds the board (mDNS name, network scan, or setup mode), polls it every 3 s, saves a reading each minute, checks every watering, refits the model |
| Model | `waterer/model.py` | Ridge regression of drying rate on temperature, humidity, season and soil level; pump response; learning from your feedback |
| Health model | `waterer/health.py` | Predictors of the plant's score, ridge fit with bootstrap ranges, recommendations, planter volume, flow calibration |
| Background | `waterer/background.py` | Start at login (systemd user service or LaunchAgent) |
| Web app | `waterer/server.py`, `waterer/static/` | The dashboard, in six tabs |

### Safety on the board

- **Hold to pump** sends a message every 250 ms while held. The board stops the pump 0.7 s after the last one, so a dropped Wi-Fi connection or closed tab can't leave it running. One press can last at most 60 s.
- A timed run is capped at 15 minutes (esp32-1.5; 120 s on older sketches, and the app warns if a plan needs longer).
- A scheduled watering (esp32-1.5) waits if the soil sensor is still watering or soaking, and the board remembers when it last watered (once it knows the time from the internet), so a power cut doesn't reset the schedule.
- Automatic watering won't run above the max temperature, and **pauses** after the max tries in a row leave the soil dry (blue light flashing fast, and a Status item). **Resume watering** restarts it; it also resumes by itself when the soil is wet. With the plan Off it never pauses (esp32-1.6).
- A new board (or one wiped) has automatic watering off until the app sends a plan (esp32-1.6). Wi-Fi power saving is off, so it answers the app promptly.

### The "soil didn't get wetter" alert

After every forward run of 3 s or more (except flow calibration runs, which go into a jug), the app waits the **check time** (default 30 min), then compares the soil reading before and after. If it dropped by less than the bigger of the **smallest drop** (default 8) and a quarter of what the model expects for that pump time, you get an alert in the dashboard, a desktop pop-up (`notify-send` on Linux, Notification Center on macOS) and, if you allowed it, a browser notification.

### The drying model

The app also fits how fast the pot dries (from temperature, humidity, season and soil level) to predict the next watering shown on Data. The time-of-year terms are held near zero until there is close to a year of data, so with 90 days kept it learns the season slowly from refit to refit.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `python3 -m venv` fails on Ubuntu | `sudo apt install python3-venv`, delete `app/.venv`, run again |
| Header says "not connected" | Home → Status → **Reconnect**, then **Check the Wi-Fi** and do the first red line. Blinking slowly = it needs Wi-Fi setup (section 2). Laptop and board must be on the same network (not a guest network) |
| Blue light flashing fast | Watering is paused: the soil stayed dry after the max tries. Check the bag and tube, then Home → Status → **Resume watering**. Testing with the sensor out of the soil? **Set the plan to Off** |
| "wrong key" | The key under Setup → Connect → Address and key must match `API_KEY` in `arduino_secrets.h` |
| Check the Wi-Fi finds nothing | Some routers block devices from seeing each other ("AP isolation" or "client isolation"). Turn it off, or type the address under Address and key |
| No desktop pop-ups on Linux | `sudo apt install libnotify-bin`, and check Setup → Notifications is on |
| Schedule options are greyed out | The board's program is older than esp32-1.5: Setup → *Plant waterer program* → **Update** |
| Run in the background is greyed out | Linux needs systemd (Ubuntu and Pop!_OS have it); not available in the simulator |
| Update over Wi-Fi fails | The board must be on and connected in the app. "Refused the key": the key under Setup → Connect → Address and key must match the board's. "Too old to update from the app" (or "No response from device" from the script): the board runs a sketch older than esp32-1.4, which can only fetch updates by connecting back through this computer's firewall; do one USB upload (`bash app/setup-giga.sh --esp32`) and updates work from then on |
