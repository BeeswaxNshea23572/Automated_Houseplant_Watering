# Installing the Plant Waterer app

This guide gets the app running on your computer: **Linux** or a **Mac**. To learn how to use it once it's running, read **[USER_GUIDE.md](USER_GUIDE.md)**.

Each step says what to do, then **why**.

## What you need

| | |
|---|---|
| **A computer** | Linux (Ubuntu, Pop!_OS or Debian, 22.04 or newer) or a Mac (macOS 11 Big Sur or newer). |
| **Python 3.9 or newer** | Step 2 below checks for it and installs it if needed. |
| **Internet, the first time only** | The first start downloads the app's libraries (about 50 MB, 160 MB once unpacked). Later starts work offline. |
| **The same Wi-Fi as the plant waterer** | The plant waterer only joins **2.4 GHz** networks. Your computer can be on the 5 GHz half of the same router. |

Nothing is installed system-wide. The app keeps its libraries in a hidden `.venv` folder inside `app`, and your data in `~/.giga-waterer`.

## Step 1: download the app

1. On the GitHub page, click **Code → Download ZIP**.
2. Unzip it: double-click the ZIP. (Safari on a Mac usually unzips it for you.)
3. Move the unzipped folder `Automated_Houseplant_Watering-main` somewhere permanent, such as your **Documents** folder.

**Why:** the app runs from this folder. If you leave it in Downloads and later clear Downloads, the app goes with it. Your data is stored elsewhere, so moving the folder never loses data.

## Step 2 on Linux

1. Open **Terminal**: press the Super (Windows) key, type `terminal`, press Enter.
2. Install Python's environment tool, once. It asks for your computer password:
   ```bash
   sudo apt install python3 python3-venv
   ```
   **Why:** Ubuntu and Pop!_OS come with Python, but not always with `venv`, which the app uses to keep its libraries in its own folder.
3. Go into the app folder. Replace the path with where you put it:
   ```bash
   cd ~/Documents/Automated_Houseplant_Watering-main/app
   ```
4. Start it:
   ```bash
   bash run.sh
   ```
   **Why:** `run.sh` checks Python, sets up the app's libraries the first time (about a minute), then starts the app and opens it in your browser.

## Step 2 on a Mac

1. Open **Terminal**: press ⌘ Space, type `terminal`, press Enter.
2. Check for Python:
   ```bash
   python3 --version
   ```
   - It prints **Python 3.9** or newer: go on to step 3.
   - A window offers to install the **command line developer tools**: click **Install**, wait for it to finish, then run `python3 --version` again. **Why:** that's Apple's own Python, which is enough.
   - Otherwise: download Python from **https://www.python.org/downloads/**, open the installer and follow it. Then close Terminal, open a new one and check again.
3. Go into the app folder. Replace the path with where you put it:
   ```bash
   cd ~/Documents/Automated_Houseplant_Watering-main/app
   ```
   **Tip:** type `cd ` (with a space), then drag the `app` folder from Finder onto the Terminal window and press Enter.
4. Start it:
   ```bash
   bash run.sh
   ```
5. If macOS asks whether **Terminal** (or **Python**) may **find and connect to devices on your local network**, click **Allow**.
   **Why:** macOS 15 and newer ask before an app may talk to devices on your Wi-Fi, and the plant waterer is one. If you clicked Don't Allow: **System Settings → Privacy & Security → Local Network**, turn on Terminal (and Python if it's listed), then click **Reconnect** in the app.

**Double-click instead of Terminal:** the `app` folder has **Plant Waterer.command**, which does the same as `bash run.sh`. The first time, macOS may refuse to open it because it came from the internet:

- **macOS 15 and newer:** try to open it once, then go to **System Settings → Privacy & Security**, scroll down and click **Open Anyway**.
- **Older macOS:** right-click it, choose **Open**, then **Open** again.

## Step 3: the first start

- Terminal shows `First run: setting up...` for about a minute, then `Plant Waterer is running: open http://localhost:8765`.
- Your browser opens on the app. If it doesn't, open **http://localhost:8765** yourself.
- **Keep the Terminal window open** while you use the app. Closing it stops the app. The plant waterer keeps watering on its own either way.

The app looks for the plant waterer on your Wi-Fi straight away. What to do next is in **[USER_GUIDE.md](USER_GUIDE.md)**, section 2.

**No plant waterer yet?** Try the app with a pretend one and 30 days of made-up history:

```bash
bash run.sh --sim
```

## Starting it next time

**The easy way:** add the Desktop icon once (below), then double-click **Plant Waterer**.

**Or** open Terminal and run the same two commands:

```bash
cd ~/Documents/Automated_Houseplant_Watering-main/app
```

```bash
bash run.sh
```

It starts in a few seconds and needs no internet.

**To add the Desktop icon,** once: in the app, **1 Setup → Desktop icon → Add the icon**. (Or in Terminal, in the `app` folder: `bash run.sh --install-shortcut`.)

From then on, double-click **Plant Waterer** on your Desktop, or find it in your apps, instead of using Terminal:
- **Linux:** it's in the apps menu (press the Super key and type *Plant*) and on the Desktop. If the Desktop icon asks, right-click it and choose **Allow Launching**. If your desktop shows no icons, pin it to the dock from the apps menu.
- **macOS:** it's in your **Applications** folder (and Launchpad and Spotlight) and on the Desktop.

The icon opens the app if it's already running, starts the background copy again if it had stopped, or else starts the app with no terminal window (to stop that one: **1 Setup → This app → Quit the app**). If you move the app folder or download it again, the icon follows the next time you start the app.

**And let it run all the time** in the background: in the app, **1 Setup → Run in the background**. It then starts when you log in, with no window, always at **http://localhost:8765** (bookmark it). If it ever stops or stops answering, it starts again by itself within a few minutes, and **1 Setup → Run in the background** says when and why. **Why:** the app only records readings while it runs, so for complete history, leave it running.

## Updating to a new version

**Automatically (the default):** the app checks GitHub's **main** branch every 6 hours and updates itself and its model, waiting until nothing is pumping, then restarts. To turn this off: **1 Setup → This app**, untick **Update automatically from GitHub**.

**By clicking:** **1 Setup → This app → Check for updates**, then **Update the app**. It downloads the new version, copies it over the app folder and restarts by itself in about a minute. An orange dot on the **1 Setup** tab means a new version is ready.

**Why it's safe:** your readings, scores, calibration, settings and everything the model learned are in `~/.giga-waterer`, not in the app folder, so the update never touches them. Before it changes anything, the app also saves a copy of the database in `~/.giga-waterer/backups` (the last 5 are kept) and keeps the old app in `~/.giga-waterer/app-before-update`. If the download fails, nothing is changed.

> Updating from the app needs the GitHub repository to be **public** (GitHub hides private ones from the app). If you cloned it with `git clone` instead of downloading the ZIP, it fetches `main` with git, which works with a private repository too (the folder must be on the `main` branch).

**By hand** (older versions without **This app**, or if the update from the app can't reach GitHub):

1. Download the ZIP again (step 1).
2. Close the app: press **Ctrl+C** in its Terminal window, or close that window.
3. Replace the old `Automated_Houseplant_Watering-main` folder with the new one.
4. Start it as usual. The first start sets up the libraries again (about a minute).

Your data is kept this way too: it's in `~/.giga-waterer`, not in the app folder.

After updating the app, it may offer a newer program for the plant waterer: **1 Setup → Plant waterer program → Update the plant waterer**. That goes over Wi-Fi, with no cable.

## Options

Add these after `bash run.sh`:

| Option | What it does |
|---|---|
| `--sim` | A pretend plant waterer with made-up history. Your real data isn't touched. |
| `--port 9000` | Use another port, if 8765 is busy. (It picks the next free one by itself anyway.) |
| `--no-browser` | Don't open the browser. |
| `--host 0.0.0.0` | Let a phone on the same Wi-Fi open the app at `http://<this computer's address>:8765`. |
| `--data /some/folder` | Keep the data somewhere other than `~/.giga-waterer`. |
| `--install-shortcut` | Add the Desktop icon, then stop. `--remove-shortcut` removes it. |
| `--open` | What the Desktop icon runs: open the running app, or start it with no terminal window. |

## Your data, backups and uninstalling

- **Where it is:** `~/.giga-waterer/waterer.db`, one SQLite file in a hidden folder in your home folder.
- **To get it in a spreadsheet:** **Dashboard → Download your data** (a CSV for any date range).
- **Back up:** copy `~/.giga-waterer` while the app is closed.
- **Uninstall:**
  1. In the app, untick **1 Setup → Run in the background**, if you ticked it, and click **1 Setup → Desktop icon → Remove the icon**.
  2. Delete the app folder.
  3. To remove your data too, delete `~/.giga-waterer`.

## If installing goes wrong

| What you see | What to do |
|---|---|
| `Python 3.9 or newer is needed` | Linux: `sudo apt install python3 python3-venv`. Mac: step 2 on a Mac above. Then run `bash run.sh` again. |
| `Could not make a Python environment` | Linux: `sudo apt install python3-venv`, then run `bash run.sh` again. |
| `Couldn't download the app's libraries` | The first start needs internet. Connect, then run `bash run.sh` again. |
| `bash: run.sh: No such file or directory` | You're not in the `app` folder. Do the `cd` step again, with the right path. |
| `Permission denied` when typing `./run.sh` | Type `bash run.sh` instead. |
| The browser shows "can't connect" | The app isn't running: look at its Terminal window for a message, or start it again. |
| Mac: the app can't find the plant waterer, but your phone can see its page | **System Settings → Privacy & Security → Local Network**: turn on Terminal (and Python). The app's **Check the Wi-Fi** button says so too. |
| Copied the folder from another computer | Nothing to do: `run.sh` notices and rebuilds the libraries. |
