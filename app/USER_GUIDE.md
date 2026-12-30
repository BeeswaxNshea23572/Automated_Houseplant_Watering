# Plant Waterer user guide

How to use the Plant Waterer app with your plant waterer. To install the app first, read **[INSTALL.md](INSTALL.md)**.

The app works the same way throughout: every box says **what to do** first, then **why**.

## 1. Safety first

> **Never plug the USB cable into the ESP32 while the 12 V adapter is plugged in.**
> Unplug one before plugging in the other. Everyday use is the 12 V adapter alone; USB is only for a first upload or for recovering the board (section 8).

**Why:** on the 12 V adapter, the L298N motor driver powers the ESP32 through its VIN pin. A USB cable powers the ESP32 too. With both plugged in, two power supplies push against each other on the same pin, which can damage the ESP32, the L298N's regulator or your computer's USB port.

Also:

- **Unplug the 12 V adapter before touching any wire.**
- **Keep the electronics above the water and away from the pot.** Give each cable a drip loop (a U-shaped dip) so water running along it drips off before reaching the box.
- **Watch it for a few days before you trust it alone.** Put a tray under the pot.
- **The L298N's heatsink gets warm; that's normal.** Too hot to keep a finger on means unplug it.

## 2. Everyday use

1. **Fill the water container** (for example an Erlenmeyer flask) with water and **plug it with the black stopper**.
2. **Push the black capacitive soil sensor into the soil**, up to the line on its side, and put the end of the water tube on the soil, inside the pot's rim.
3. **Plug in the plant waterer's 12 V adapter.** Both red power lights come on.
4. **Start the app** on your computer (INSTALL.md, "Starting it next time").
5. **Read the Status box** near the top of the **Dashboard**. "All good" means there's nothing to do.

The plant waterer does the watering itself, following the plan the app last sent it. It keeps watering when the app is closed or the computer is asleep. The app is needed to **change** the plan and to **record** readings: it records while it's running (**1 Setup → Run in the background** keeps it running, on Linux even while you're logged out). From plant waterer program **esp32-2.0**, the plant waterer also notes a reading every 5 minutes and keeps the last 4 days, so when the app was away (laptop asleep, logged out, app closed) it fills in the gap as soon as it's back. That memory starts afresh if the plant waterer restarts or loses power.

**Watering starts Off.** A new plant waterer waters only when you tell it to, until you choose and save a watering plan (section 3, the top of **3 Pump**).

### The blue light on the ESP32

| Blue light | What it means | What to do |
|---|---|---|
| **Off** | All good: it's on your Wi-Fi. | Nothing. |
| **Slow blink** (about 1 a second) | It's not on your Wi-Fi: new, or your Wi-Fi changed. | **1 Setup → Connect** button: it opens the Wi-Fi form. |
| **Fast flash** (about 3 a second) | Watering is **paused**: it watered several times and the soil stayed dry. | Check the water container and tube, then **Dashboard → Status → Resume watering**. |

The fast flash is not a connection problem. It's common while testing with the soil sensor out of the soil: the sensor then reads "dry" forever. Set the plan to **Off** while testing.

## 3. First-time setup, in order

The tabs numbered **1**, **2** and **3** are the one-time setup, in order. The **Instructions** box at the top of the **Dashboard** (folded: click it to open) ticks each one off when it's done.

### 1 Setup: connect the plant waterer

1. Plug in the plant waterer's 12 V adapter and start the app.
2. Wait about 10 seconds. If the header says **ESP32 connected**, go to step 2 (Calibrate). **Why:** the app finds a plant waterer that's already on your Wi-Fi by itself: first by its name, `plantwaterer.local`, then by checking every address on your network.
3. Not connected? On the **1 Setup** tab, in the **Connect** box, check the **Wi-Fi name**: the app fills in your router's **2.4 GHz** name when it can (often ending in **2G**, never 5G; click the box for nearby networks). Type the **Password** and click **Connect**.
   **Why:** the ESP32 can only join 2.4 GHz Wi-Fi; your computer can stay on 5 GHz. If you type a 5G name, the app warns you and changes it to the 2G one.
4. Wait up to a minute. If the plant waterer is waiting for Wi-Fi (blue light **blinking slowly**), your computer hops onto its setup Wi-Fi (**Plant-Waterer-Setup**) for about 20 seconds to hand over the name and password, then comes back. **Why:** until it knows your Wi-Fi, that's the only way to reach it. If it can't find it at all, the box shows the one thing to fix. If it doesn't work, the password stays in its box so you can check it (**Show password**) and try again. Once it has been handed over, it leaves the box, and once the plant waterer has joined with it, the app keeps it safely on your computer: in the Mac's **Keychain**, in the Linux login keyring if `secret-tool` is installed (`sudo apt install libsecret-tools`), or otherwise in a file in the app's data folder that only your user account can read. Next time, for the same Wi-Fi name, leave the password empty (the box says *saved*). **Clear this computer's data** forgets them.
5. **To move it to another Wi-Fi later** (new router, changed password), it's the same box: type the new name and password, then **Connect**. If it can't join within about 40 seconds, it goes back to the old one by itself.

**Can't do it from the computer?** Use a phone: join the Wi-Fi **Plant-Waterer-Setup** (password `plantsetup`). The setup page opens by itself, or go to **http://192.168.4.1**.

The Wi-Fi details stay on the plant waterer through power cuts and updates.

### 2 Calibrate: the soil sensor, the planter and the pump rate

**What you need:** a glass of water, a paper towel, and some dry soil from this plant's pot.

**Why:** the soil sensor reports a number, not "wet" or "dry". These four readings set the scale for **your** sensor in **your** soil, so the app knows what 0 % and 100 % moisture look like, and when to water.

Follow the four steps on the **2 Calibrate** tab, in order. Each **Record** averages 10 seconds of readings, and saves the temperature and humidity with it.

1. **In water:** push the sensor into the glass **up to the line on its side**, no further. The top, with the electronics, must stay dry. Wait until the number stops changing, then **Record**.
2. **Dry soil:** wipe the sensor, push it into dry soil from this plant, as deep as it sits in the pot, then **Record**.
3. **Clean and dry:** wipe it clean, hold it in the air by the top, then **Record**.
4. **Watered soil:** put it back in the pot where it lives, water the plant, wait the 1-minute countdown, then **Record**.

Then, under the steps, click **Use it** next to the suggested **Dry at** number. **Why:** that's the reading at which the soil counts as dry, part-way between your dry and watered soil.

**What normal numbers look like on the ESP32:** about **640 in air** and close to **0 in water**. Higher means drier. **Watered soil should read well below air.** If it reads almost the same (say 630 against 640 in air), the app warns you: push the sensor in up to its line, press the soil firmly around it, water close to it, wait 5 minutes and record **Watered soil** again. **Why:** the sensor only sees water touching its long flat part; air pockets read as dry.

**If the app says Watered soil reads drier than Dry soil** (a higher number), the two readings are the wrong way round: wetter soil always reads lower. Record **Watered soil** again 5 minutes after a good watering. If it still reads higher, record **Dry soil** again once the soil has really dried out.

**Then the planter** (the **Planter** box, below **Your calibration**): type the pot's **inside diameter** and the **depth of the soil**, in cm. The app works out the soil volume in litres (or type the litres yourself). Click **Save planter**. **Why:** the soil volume sets how much water the watering plan on **3 Pump** suggests, and it's one of the model's predictors.

**Then the pump rate** (the **Pump rate** box, below **Planter**). It starts with this kit's measured rate: **200 mL in 140 seconds** (85.7 mL a minute; 1 L takes 11 min 40 s). Changed the tubing (a longer tube, a drip ring, a splitter) or the pump? Measure your own, either way:

- **Type it in:** run the pump into a measuring jug for a timed while (**Hold to pump** on **3 Pump**), then type the mL and the seconds and click **Save**.
- **Or measure it:** hold **Hold to prime** until water comes out of the tube and empty the jug, type the mark you'll fill to, click **Start**, then **Reached** when the water gets to the mark.

**Why:** the rate turns every amount in mL into pumping time. Wrong runs can be deleted under **Your measurements**; **Pump speed** (60–255) is folded away below it. The pump rate is saved on this computer and copied to the plant waterer with the soil calibration.

**Calibrate again** when you move the sensor to another pot, change the soil, or replace the sensor. It's worth recording **Watered soil** again after other waterings too: the model learns from it.

**Where it's saved:** on this computer, and a copy on the plant waterer itself (its program 1.7 or later). Each time you record or change something, the app saves it here first, then copies it over the plant waterer's. The line under **Your calibration** says where it's saved. **Why:** another computer, or whoever you give the plant waterer to, loads the calibration from the board the first time it connects, so they don't have to redo it.

**The temperature and humidity sensor (DHT22) needs no calibration:** it's calibrated at the factory. Just check it reads something sensible for the room.

**Check the wiring** (at the bottom of the tab) shows the live readings once a second, with a check for each sensor. Use it if a number looks wrong.

### 3 Pump: the watering plan, and watering by hand

The tab is one box with three parts. Each has its buttons on the left and what to do on the right.

**Watering plan** (top):

1. Not sure how much? Open **Suggestions for your pot** (it's open the first time): a table of how much and how often for different kinds of plant (succulents, snake plant, most leafy houseplants, moisture lovers, herbs), for the planter you measured on **2 Calibrate**. Click **Use it** on your kind of plant.
2. Check **when** (on a schedule, when the soil is dry, or both) and **how much** (mL), then click **Save plan**. The box on the right then shows the plan and the next watering.
   **Why:** the plant waterer follows the plan by itself, even with the app closed, so it starts Off until you've chosen. The suggestions are rules of thumb for a pot with a drainage hole; adjust them from how the plant does.

To stop all automatic watering, choose **Off** and click **Save plan**. **More watering settings** (folded away) has the soil sensor's details: Dry at, dry period, soak time, the temperature limit and max tries.

**Water once:** type an amount in mL, then click **Water now** to pump it once, or **I watered it** if you watered with a jug (leave the mL empty if you don't know). **Stop the pump** ends any watering.
**Why:** the plan doesn't change, and a logged watering counts in the model instead of looking like the weather.

**Hold to pump:** hold **Forward** to water, **Backward** to pull water back into the water container. It runs only while you hold it (mouse, touch, or Space/Enter), at most 60 s, and stops within a second if the Wi-Fi drops.
**Why:** to prime the tube, empty it before moving the plant, or check the pump works both ways.

## 4. The tabs

Each tab has its own climate in the panel at the top: the Andean desert on the **Dashboard**, Colorado around Conundrum Hot Springs on **1 Setup**, the Mediterranean coast on **2 Calibrate**, the Costa Rica rainforest on **3 Pump** and the Pacific Northwest rainforest on **Model**. Every few seconds a gust crosses the panel; move the pointer over the plants to brush them.
The panels follow your computer's clock: **day from 6 AM to 7 PM** (sun, clouds, light), **night from 7 PM to 6 AM** (stars and moon), in light and dark mode alike. To see another hour, add `?hour=21` to the page's address, for example `http://localhost:8765/?hour=21#setup`.
The San Pedro cactus on the **Dashboard** starts to bloom on the **3rd** of every month and is in full bloom on the **4th** (by your computer's date). Its flowers glow at night. To see the bloom on another day, add `?day=4` to the page's address, for example `http://localhost:8765/?day=4` (or both: `?day=4&hour=21`). A greenhouse vine runs along the bottom of every page.
They're only decoration. If your computer is set to reduce motion, the panels hold still.

**Every box has the same layout:** its name and buttons on the left, and on the right a line on what to do and a short **Why**. Charts and tables run the full width underneath. On a phone the right-hand text drops below the buttons.

### Dashboard

The first tab: everything to look at, top to bottom.

- **Instructions** (folded away: click to open): the one-time setup, with ticks, and what to do regularly. Its title shows how many setup steps are done.
- **Status:** whether the plant waterer is connected, and anything that needs you, each with a button to fix it: **Connect**, **Resume watering**, **Dismiss**. Each problem shows once: if it happens again before you click **Dismiss**, the same card shows the newest details and "First seen …, N times, last …", and there's no second pop-up.
- **Latest readings:** soil moisture, temperature, humidity, what the plant waterer is doing, the next and last watering, and the Wi-Fi signal. They grey out if the readings are old (not connected).
- **How does the plant look today?** Score the plant from 1 (poor) to 5 (thriving), with a note if you like, then click **Save**. Do this **at most once every 2 days, at least once every 2 weeks**, and whenever a change is clear.
  **Why:** the **Model** tab learns from these scores which watering keeps your plant healthy. It needs at least 5.
- **History:** moisture, temperature and humidity over **1 hour**, 24 hours, 7, 30 or 90 days, with each watering marked (▼). Point at the chart to read the values. A **shaded stretch** labelled *no readings* is time with nothing recorded: the line stops there instead of drawing a straight line across. Point at the label to see why (usually the app wasn't running and the plant waterer had nothing kept for then).
  - **Moisture axis: 0–100 %** (the default) keeps the same scale every time, so weeks compare.
  - **Scale to max** stretches the moisture axis from the lowest to the highest reading in the chosen time, to show small changes. The readings themselves don't change.
- **Download your data:** see section 5.

### 1 Setup

- **Connect:** **Wi-Fi name**, **Password** and one **Connect** button. It finds the plant waterer (even at a new address), gives it your Wi-Fi if it's waiting for one, moves it to another Wi-Fi if you type a new name, or shows the one thing to fix. Folded away: **Address and key** (the plant waterer's address on your Wi-Fi and its key, the password the app shows it before it obeys: you likely never need to change them; **Change its key** gives it a new one, on the plant waterer and in the app together, and needs plant waterer program **esp32-1.9** or later), and **Wipe and clear**: **Wipe the plant waterer** (for the next person: see section 7; afterwards the Wi-Fi name and password boxes are empty and the app looks again for nearby networks) and **Clear this computer's data** (deletes the readings, waterings, plant scores, alerts, settings and saved Wi-Fi passwords this app keeps on your computer; it keeps how to reach the plant waterer, the plan goes back to Off, and the calibration and pump rate come back from the plant waterer when it connects).
- **Notifications:** desktop pop-ups for problems and score reminders, on or off.
- **Quit** (top right of every page): stops the app on this computer, including the background copy. The plant waterer keeps watering. To open it again, double-click the **Plant Waterer** icon (with Run in the background on, it also starts by itself after the computer restarts).
- **Your Wi-Fi password on the plant waterer:** it keeps one copy, the one it joins with, so it rejoins by itself after a power cut. From program **esp32-2.2**, the first time a new program starts (after an update from the app, or a USB upload) it removes every other copy, once: the previous program kept from the last update, any crash record, the copy the ESP32 kept by itself before esp32-1.8, the details of an earlier Wi-Fi change, and old values the settings memory still held. The first start after an update takes a few seconds longer for this. **Wipe the plant waterer** removes the last copy when you give it away.
- **Run in the background:** run the app with no window, always at http://localhost:8765. On Linux it also keeps going after you log out, and starts when the computer starts (if your computer asks for an administrator for that, the box shows the one command to run in a Terminal: `loginctl enable-linger`). On a Mac it runs while you're logged in. Nothing runs while the computer sleeps: the plant waterer's own memory covers that. If it stops or stops answering, it starts again by itself, and this box tells you when it last stopped unexpectedly and why.
- **Desktop icon:** **Add the icon** puts **Plant Waterer** on your Desktop and in your apps. Double-click it to open the app: it opens the running copy, starts the background copy again if it had stopped, or starts the app with no window. **Remove the icon** takes it away.
- **This app:** **Update automatically from GitHub** is on to start with: every 6 hours the app checks GitHub's main branch, and if there's a new version it updates itself and its model, waiting until nothing is pumping, then restarts. Untick it to update only when you click **Check for updates**, then **Update the app**. Your data, calibration and model stay in `~/.giga-waterer` and are never touched; a copy of the database is saved in `~/.giga-waterer/backups` first. An orange dot on the **1 Setup** tab means a new version is ready.
- **Plant waterer program:** the version on the board and the newest one; **Update the plant waterer** sends it over Wi-Fi. After updating the app, check here: a new app often brings a new program for the board.
- **Data:** how many days of readings to keep (up to 90) and how far back the model looks.

### 2 Calibrate and 3 Pump

See section 3: **2 Calibrate** has the soil sensor, the planter and the pump rate; **3 Pump** has the watering plan, **Water once** and **Hold to pump**.

### Model

What goes with a healthy plant, from your scores: recommendations (what to try next), which conditions help or hurt, and charts to explore them. It finds patterns, not proof: change one thing at a time for a couple of weeks, and keep scoring.

**Model plugin** (at the bottom): the model is a separate plugin, so it can improve without a new app.
- **It updates itself** along with the app (unless you turned off automatic updates). **Check for a newer model** checks now; **Go back to the previous model** undoes a change. A new model just learns from your scores and readings again: they aren't changed.
- **Propose it on GitHub** sends the model as a pull request. GitHub opens with the file name filled in and the code copied: sign in, paste the code if the big box is empty, then **Propose new file → Create pull request**.
- **Save the model file** gives you the `.py` file to send someone; they use **Install a model file** in their app.
- Only the model's code is ever shared, never your readings or scores. A model is a small program: the app checks it and tests it before using it, but **only install model files from people you trust**.

## 5. Recording and downloading your data

**What the app records by itself**, while it's running:

- a **reading every minute**: soil sensor number, soil moisture %, temperature, humidity, and what the plant waterer was doing;
- **every watering**: when, how long, how many mL, and why (automatic, schedule, a button, or by hand).

**What you record:**

- **plant scores** on the Dashboard (section 4);
- **hand waterings** on 3 Pump → **Water once** → **I watered it**;
- optionally, a new **Watered soil** reading on 2 Calibrate after a watering.

**Readings are kept for 90 days** (change it on 1 Setup → Data); scores, waterings, calibrations and settings are kept for good. Download them regularly if you want a longer record.

**Where it's kept:**

| Where | What |
|---|---|
| This computer, in `~/.giga-waterer` | Everything: readings, waterings, plant scores, calibration, settings, the model and alerts. |
| The plant waterer | Its Wi-Fi, its key, the watering settings the app sent, and a copy of the calibration (program 1.7 or later). These survive power cuts. |
| Online | Nothing. The app only checks GitHub for updates. |

**To download a spreadsheet (CSV):**

1. On the **Dashboard**, scroll to the **Download your data** box at the bottom.
2. Pick **From** and **To** (date and time), or a quick range: **Last 24 h**, **Last 7 days**, **Last 30 days** or **Everything**. It shows how many rows that is.
3. Click **Download CSV**. It has everything in that time: readings, waterings and plant scores (the **Record** column says which). The file goes to your Downloads folder, named with the plant and the dates, e.g. `plant-waterer_pothos_2026-12-18_0900_to_2026-12-25_0900.csv`.
4. Open it in Excel, Numbers, LibreOffice or Google Sheets.

**What's in it:** one table, oldest first, one row per reading, watering or score. The **Record** column says which, so you can filter. The columns are:

| Column | What it holds |
|---|---|
| Date, Time | Your computer's local date (YYYY-MM-DD) and time (24-hour). |
| Timestamp (ISO 8601) | The same moment with its UTC offset. |
| Record | reading, pump run, hand watering, or plant score. |
| Soil sensor (raw) | The sensor's number: higher is drier. |
| Soil moisture (%) | That number on your calibration's scale: 0 % in air, 100 % in water. |
| Temperature (°C), Humidity (%) | Room air, from the DHT22. |
| Board state, Pump running | What the plant waterer was doing. |
| Water (mL), Pump time (s) | Each watering's amount and how long the pump ran. |
| Pump direction, Watering source | Forward or backward; automatic, schedule, hold button, timed run, or by hand. |
| Into the pot | "no" for runs caught in a measuring jug. |
| Soil before watering (raw) | The reading just before the pump started. |
| Plant score (1-5), Note | What you entered on the Dashboard. |

## 6. When something goes wrong

Start with **Dashboard → Status**: it lists the problem and a button to fix it.

| What you see | What to do |
|---|---|
| **Not connected** | Click **Connect** (Setup tab, or Status on the Dashboard) and do what it says. |
| Blue light **blinking slowly** | It's not on your Wi-Fi: **1 Setup → Connect**. |
| Blue light **flashing fast** | Watering is paused: check the water container and tube, then **Status → Resume watering**. Testing with the sensor out of the soil? Set the plan to **Off**. |
| "Pumping didn't wet the soil" | The water container may be empty or its stopper loose, the tube kinked or out of the pot. Fix it, then **Dismiss**. |
| "Wrong key" | **1 Setup → Connect → Address and key**: the key must match the plant waterer's (`plants` unless you changed it). |
| Connect says **Can't find it** | Your computer and the plant waterer must be on the same network, not a guest network. Some routers stop devices seeing each other ("AP isolation" or "client isolation"): turn that off in the router. |
| The ESP32 restarts when the pump starts | The 5 V supply dips: see the build deck's last step ("Fix problems"). |
| The page says **This page lost the app**, or http://localhost:8765 doesn't open | Double-click the **Plant Waterer** icon: it starts the app again, or the background copy if that had stopped. Then look at **1 Setup → Run in the background** for why it stopped. No icon yet? In the `app` folder run `bash run.sh`. |
| Mac: can't find it, though a phone can see it | **System Settings → Privacy & Security → Local Network**: turn on Terminal (and Python). |
| No desktop pop-ups on Linux | `sudo apt install libnotify-bin`, and check **1 Setup → Notifications** is on. |
| Schedule options are greyed out | The plant waterer's program is old: **1 Setup → Plant waterer program → Update**. |

**Tip:** in your router's settings, give the plant waterer a fixed address (a "DHCP reservation"), so its address never changes.

## 7. Giving it as a gift

1. Print **`docs/quick-start.html`** (in the main folder; one page) and put it in the box: plug in, download the app, install it, and the app does the rest. It also has the safety rules and what the lights mean.
2. **Send your calibration with it:** check **2 Calibrate → Your calibration** says *Saved on this computer and on the plant waterer*. If it says *this computer only*, update the plant waterer's program first (**1 Setup → Plant waterer program**). **Why:** their app loads your soil sensor and pump calibration from the board the first time it connects. They only need to calibrate again if they move the sensor to a different pot or soil, and that then replaces the copy.
3. Wipe the plant waterer: **1 Setup → Connect → Wipe and clear → Wipe the plant waterer**. It erases everything saved on it except the calibration copy: your Wi-Fi name and password, its key, its watering plan and settings, and when it last watered. From program **esp32-2.1** it also erases the previous program it kept from its last update (which may have your Wi-Fi details built in, if it was once installed by USB) and any crash record, so no copy of your Wi-Fi details is left. It restarts in setup mode (blue light blinking slowly), and doesn't water until its new owner chooses a plan. Nothing on your computer is deleted.
   **Why:** the next person installs the app and starts fresh, with their own Wi-Fi and plan, and none of yours. Update the plant waterer's program first (**1 Setup → Plant waterer program**) so the wipe is complete: the Wipe box says if its program would leave something behind. If its own program was installed by USB with your Wi-Fi details built in, a wipe can't remove those: the app replaces it with its own copy (no Wi-Fi details in it) by itself, once, when it connects (Status says *Removing your Wi-Fi password from its program*); if that didn't work, the Wipe box says so and the program card offers **Reinstall it**. Anyone with a USB cable and a flashing tool can read whatever is left on the ESP32, so this matters; if it ever left your hands unwiped, change your Wi-Fi password.
4. Give them this folder (or the GitHub link) and **INSTALL.md**.

## 8. Connecting by USB (only when needed)

You only need USB for the very first upload of the program, or to recover a board that no longer joins Wi-Fi. Updates go over Wi-Fi from the app.

1. **Unplug the 12 V adapter** from the wall.
2. **Move the red VIN wire from 8e to 3e** on the breadboard (an empty strip). The black wire stays where it is.
3. **Plug the USB cable** into the ESP32 and your computer. The ESP32's red light comes on.
4. Do what you needed (TECHNICAL.md, "Uploading the program by USB"). The pump can't run on USB: that's expected, as the pump needs the 12 V adapter.
5. **Going back:** unplug USB, move the red VIN wire back from 3e to 8e, then plug in the 12 V adapter.

**Why park the VIN wire:** with it in 8e, the L298N's 5 V reaches the ESP32's VIN pin. Moving it to an empty strip disconnects that supply, so USB is the only one. Never have USB and the 12 V adapter plugged in together, even with the wire parked: it's one simple rule that's easy to remember.

## 9. More detail

- **[TECHNICAL.md](TECHNICAL.md):** how the app and the board work, uploading the program by USB, updating it over Wi-Fi from a terminal, and the safety built into the board.
- **The ESP32 build deck** (`decks/esp32-watering`, or `dist/esp32-watering.html` to open in a browser): the build, step by step, with wiring diagrams.
