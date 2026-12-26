# Plant Waterer app

A dashboard for your computer (**Linux or macOS**) that connects to the plant waterer over your home Wi-Fi. Use it to set up the plant waterer, calibrate it, choose how it waters, keep a record of the plant, and download your data.

The plant waterer does the watering itself. If the computer is off, it keeps watering with the last plan the app sent.

> **Safety:** never plug the USB cable into the ESP32 while the 12 V adapter is plugged in. Everyday use is the 12 V adapter alone. See [USER_GUIDE.md](USER_GUIDE.md), section 1.

## Start here

| Read this | When |
|---|---|
| **[INSTALL.md](INSTALL.md)** | First: installing and starting the app, step by step, on Linux or a Mac. Also updating and uninstalling. |
| **[USER_GUIDE.md](USER_GUIDE.md)** | Then: connecting the plant waterer, calibrating, choosing a watering plan, recording and downloading data, fixing problems. |
| **[TECHNICAL.md](TECHNICAL.md)** | Optional: how it works, uploading the board's program by USB, the safety built into the board. |

## Quick start

In Terminal, in this `app` folder:

```bash
bash run.sh
```

The first start takes about a minute and needs internet. Then the app opens in your browser at **http://localhost:8765**. No plant waterer yet? Try `bash run.sh --sim`.

## What's in this folder

| File or folder | What it is |
|---|---|
| `INSTALL.md`, `USER_GUIDE.md`, `TECHNICAL.md` | The guides. |
| `run.sh` | Starts the app (Linux and macOS). |
| `Plant Waterer.command` | macOS: double-click to start the app. |
| `open.sh` | What the Desktop icon runs (**1 Setup → Desktop icon**): opens the app, starting it if needed. |
| `upload-sketch.sh` | Uploads the board's program by USB (first upload or recovery only). |
| `requirements.txt` | The Python libraries the app uses; `run.sh` installs them. |
| `waterer/` | The app itself (Python and the web page). |
| `plugins/` | The plant-health model, as a plugin the app can update and share (see `plugins/README.md`). |
| `VERSION` | This app's version: the app compares it with GitHub's to update itself. |
| `firmware/` | The ESP32 program the app can send to the board over Wi-Fi. |
| `.venv/` | Made by the first start: the app's own copy of its libraries. Safe to delete; it's remade. |

Your data isn't in this folder: it's in `~/.giga-waterer`, so replacing the folder with a new version keeps it.
