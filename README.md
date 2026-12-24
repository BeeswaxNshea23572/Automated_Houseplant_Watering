# Arduino GIGA R1 decks

Two beginner slide decks for the Arduino GIGA R1, plus every sketch they use.

| Deck | What it covers |
|---|---|
| **GIGA R1 for Beginners** (`decks/giga-basics`) | What a microcontroller is, a tour of the board, voltage, current and resistance, resistors, LEDs, breadboards, the Arduino IDE, and three starter projects. |
| **GIGA Plant Watering Build** (`decks/plant-watering`) | A 42-step build of an automatic house-plant waterer, ending with a boxed version: pump through the box wall, a soldered board, a 1 m soil-sensor cable, the GIGA powered from the 12 V adapter through VIN, and the water kept separate: capacitive soil sensor v2.0, DHT22, L298N motor driver and a Kamoer 12 V peristaltic pump. |
| **ESP32 Plant Waterer Build** (`decks/esp32-watering`) | An 18-step build of the gift version on an ESP32 dev board: shopping list, pin map, wiring maps for the sensors, L298N, pump and 5 V power, a whole-circuit schematic, a 16-wire checklist, laptop setup, first power-up, upload, phone Wi-Fi setup, calibration and troubleshooting. Offline copy: `dist/esp32-watering.html`. |
| **GIGA Watering Software Guide** (`decks/software-guide`) | Installing the Arduino IDE on Linux, connecting the GIGA, every test sketch and the final program explained line by line, plus the complete code. |

## Viewing the decks

- **Standalone HTML:** open any file in `dist/` (`giga-basics.html`, `plant-watering.html` or `software-guide.html`) in a browser. Use the arrow keys or click to move between slides. Fonts load from Google Fonts when you're online. The small icons show as plain dots here; the online decks show the full icons.
- **Copy-friendly software guide:** `docs/software-guide.html` has every command and sketch in plain text with Copy buttons. Copy code from there or from `sketches/`, not from the slides, whose spacing characters break the compiler.
- **Gift quick-start card:** `docs/gift-quickstart.html` is a printable page for someone receiving a finished waterer: Wi-Fi setup from their phone, starting the app, what the lights mean.
- **Packing plan:** `docs/packing-plan.html` covers boxing the build: box choice, holes, layout, 12 V to VIN, the longer soil-sensor cable, waterproofing and a shopping list.
- **Rebuild after editing:** `python3 tools/build_html.py`

## Laptop app (Plant Waterer dashboard, ESP32 or GIGA)

`app/` is a dashboard for Linux and macOS that finds the plant waterer (ESP32 or GIGA) on your Wi-Fi by itself, can put a new board on your Wi-Fi from the laptop, and shows live and history charts, correlation plots, a drying model that refits itself, hold-to-pump and reverse controls, feedback that the model learns from, and an alert when pumping doesn't wet the soil. Try it without hardware:

```bash
cd app && ./run.sh --sim
```

Setup and details: **[app/README.md](app/README.md)**.

## Sketches

Open any `.ino` file in the Arduino IDE (board: **Arduino Giga R1**, from the *Arduino Mbed OS Giga Boards* package).

| Sketch | Deck step |
|---|---|
| `sketches/blink` | Beginner: Blink |
| `sketches/button` | Beginner: project 1 |
| `sketches/knob_dimmer` | Beginner: project 2 |
| `sketches/serial_knob` | Beginner: project 3 |
| `sketches/soil_sensor_test` | Watering: step 22 (calibrate) |
| `sketches/pump_test` | Watering: step 24 (first power-up) |
| `sketches/dht22_test` | Watering: step 23 (needs *DHT sensor library* by Adafruit) |
| `sketches/sensor_test` | Both sensors at once (soil + DHT22), USB only |
| `sketches/plant_watering` | Watering: steps 26 to 28 (the final program) |
| `sketches/plant_watering_wifi` | The final program plus Wi-Fi, for the laptop app (copy `arduino_secrets.example.h` to `arduino_secrets.h` first) |
| `sketches/plant_watering_esp32` | The same program for an ESP32 dev board (ESP-WROOM-32): phone Wi-Fi setup with a pop-up page, `plantwaterer.local`; upload with `bash app/setup-giga.sh --esp32` |

## Build status

See **[docs/WIRING.md](docs/WIRING.md)** for a photo of the bench build, what has been tested, and this build's calibration.

- Soil sensor and DHT22 (MTDELE AM2302 module) tested on USB: soil reads **~855 in air** and **~317 in water**; DHT22 reads about 20.7 °C / 45 %.
- `DRY` is set to **640** in `plant_watering.ino` (water + 0.6 × (air − water)).
- Tested with Pop!_OS, Arduino IDE 2, Arduino Mbed OS Giga Boards 4.6.0 and DHT sensor library 1.4.7 by Adafruit.
- Pump and 12 V side: waiting on the power adapter.

## Plant waterer wiring

| From | To |
|---|---|
| GIGA 3V3 / GND | breadboard + rail / − rail |
| Soil sensor VCC / GND / AOUT | + rail / − rail / GIGA A0 |
| DHT22 + / − / out | + rail / − rail / GIGA D2 |
| L298N IN1 / IN2 | GIGA D9 (PWM) / GIGA D8 |
| L298N ENA | jumper cap **on** |
| L298N 12V / GND | 12 V adapter + / adapter − **and** breadboard − rail |
| L298N 5V | nothing |
| Pump + / − | L298N OUT1 / OUT2 |

Set `DRY` in `plant_watering.ino` to the number you measured in step 22. No resistors are needed: the DHT22 board has its pull-up built in.

## Repo layout

```
decks/<name>/deck.json    title, slide order, fonts
decks/<name>/deck.css     shared styles
decks/<name>/slides/*.html one <section> per slide
dist/                     built standalone viewers
sketches/                 Arduino sketches
app/                      laptop dashboard (Python, runs on Ubuntu and macOS)
tools/build_html.py       builds dist/
```
