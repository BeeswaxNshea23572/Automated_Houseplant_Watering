# Automated Houseplant Watering

A plant waterer you build yourself, and the app that runs it. An **ESP32** board reads a soil-moisture sensor and a temperature and humidity sensor, and runs a small 12 V pump to water the plant. A laptop app (**Linux or macOS**) connects to it over Wi-Fi to set it up, choose how it waters, keep a record of the plant, and download the data.

> **Safety:** never plug a USB cable into the ESP32 while the 12 V adapter is plugged in. Everyday use is the 12 V adapter alone.

## Start here

| I want to… | Go to |
|---|---|
| **Set up a plant waterer someone gave me** | Print **[docs/quick-start.html](docs/quick-start.html)** (one page), then follow it. |
| **Install the app** | **[app/INSTALL.md](app/INSTALL.md)**: step by step, on Linux or a Mac. |
| **Use the app** | **[app/USER_GUIDE.md](app/USER_GUIDE.md)**: connecting, calibrating, watering plans, recording and downloading data, fixing problems. |
| **Build one** | The **ESP32 build deck**: download **[dist/esp32-watering.html](dist/esp32-watering.html)** and open it in a browser. 20 steps: safety, every wire, the first upload, calibration and recording data. |
| **Know how it works** | **[app/TECHNICAL.md](app/TECHNICAL.md)**: the app, the board's program, uploading by USB, the safety built in. |

## The quick version

1. **Plug in the plant waterer's 12 V adapter.**
2. **Download this repository:** the green **Code** button → **Download ZIP**, then unzip it.
3. **Install and start the app,** following [app/INSTALL.md](app/INSTALL.md). In short, in Terminal:
   ```bash
   cd Automated_Houseplant_Watering-main/app
   ```
   ```bash
   bash run.sh
   ```
4. **The app does the rest.** It opens in your browser and walks you through setup, including connecting the plant waterer to your Wi-Fi.

No plant waterer yet? `bash run.sh --sim` runs the app with a pretend one.

## What the app does

- **Finds the plant waterer** on your Wi-Fi by itself, and puts a new one on your Wi-Fi from the laptop (or a phone).
- **Status box:** anything that needs you (lost connection, paused watering, a watering that didn't wet the soil), each with what to do, why, and a button to fix it.
- **Calibrates the soil sensor** in four guided steps, and knows the pump's rate (this kit: 200 mL in 140 s), so you water by the mL. A copy of the calibration is kept on the board, so it goes with the plant waterer if you give it away.
- **Watering plans:** off until you choose one; then on a schedule, when the soil is dry, or both. Suggestions for your pot size and kind of plant (succulents, snake plant, leafy houseplants, moisture lovers, herbs).
- **Records** soil moisture, temperature, humidity and every watering, plus your 1–5 scores of how the plant looks, and **learns** which watering keeps it healthy. The model is a **plugin**: it updates from GitHub, and you can share yours as a pull request or a file.
- **Charts** from the last hour to 90 days, and a **CSV download** for any date range.
- **Updates itself** from GitHub's main branch, automatically unless you turn it off (**1 Setup → This app**), keeping all your data, and **updates the board's program over Wi-Fi**. It can **run in the background** from login (restarting itself if it ever stops) and has an optional **Desktop icon**.

## What's in this repository

| Folder | What's in it |
|---|---|
| `app/` | The laptop app, with its guides: `INSTALL.md`, `USER_GUIDE.md`, `TECHNICAL.md`. The model plugin is in `app/plugins/`. |
| `sketches/plant_watering_esp32/` | The ESP32's program (Arduino sketch). The app ships a compiled copy in `app/firmware/`. |
| `decks/esp32-watering/` | The ESP32 build deck's source (one HTML file per slide). |
| `dist/` | Decks built into single HTML files you can open in a browser. |
| `docs/` | The printable one-page Quick Start. |
| `tools/` | `build_html.py` (rebuilds `dist/`), `build_firmware.sh` (rebuilds `app/firmware/`). |

## The ESP32 build at a glance

| Part | Connects to |
|---|---|
| DFRobot capacitive soil sensor (SEN0308) | 3V3, GND, signal → **GPIO34** |
| DHT22 (temperature, humidity) | 3V3, GND, signal → **GPIO4** |
| L298N motor driver | IN1 → **GPIO25**, IN2 → **GPIO26**; 12 V adapter on its 12V and GND screws |
| 12 V peristaltic pump | L298N OUT1 and OUT2 |
| ESP32 power | **VIN ← L298N 5V screw** (never 12 V) |

The build deck has the full shopping list, breadboard layout, a 16-wire checklist and a schematic.

## The Arduino GIGA R1 version

The earlier version built on an **Arduino GIGA R1**, with a beginner's course, its own build deck, software guide and sketches, now lives in its own repository: **[Plant_Watering_Arduino_Version](https://github.com/BeeswaxNshea23572/Plant_Watering_Arduino_Version)**. This app is for the ESP32 only.

## Editing the decks

Each deck is `decks/<name>/deck.json` (title, slide order), `deck.css` and `slides/*.html` (one `<section>` per slide). After editing, rebuild the standalone files:

```bash
python3 tools/build_html.py
```
