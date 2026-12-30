// Plant waterer for an ESP32 dev board (ESP32-WROOM-32, "ESP32 Dev Module")
// Talks to the laptop app in app/ exactly like the GIGA version does.
//
// It waters by itself, even when the laptop is off:
//   1. soil reading rises above DRY            -> "dry"
//   2. it stays dry for HOLD minutes           -> pump runs forward for PUMP seconds
//   3. wait SOAK minutes; still dry?           -> water again (up to MAX_TRIES)
//   4. still dry after MAX_TRIES               -> stop, blue LED flashes fast
// and/or on a schedule: every N days it pumps one watering (the app sets the
// pump time from a volume in mL). "Every N days" counts from the last automatic
// watering and survives power cuts (it reads the time from the internet).
//
// Wi-Fi setup from a phone: with no Wi-Fi saved (or if it can't join the saved one
// for about a minute) it makes its own network "Plant-Waterer-Setup" (password
// "plantsetup"); the blue LED blinks slowly. Join it and the setup page opens by
// itself (or open http://192.168.4.1). Pick your Wi-Fi, type the password: saved
// in flash, survives power cuts and re-uploads. On your Wi-Fi it is also
// http://plantwaterer.local
//
// Updates over Wi-Fi: once this sketch is on the board (one USB upload), new versions
// go over Wi-Fi while it runs on the 12 V adapter alone: the app's 1 Setup ->
// "Update the plant waterer".
// The laptop sends the file to POST /update, so its firewall needn't let anything in.
// The key is the app key (API_KEY, "plants" unless you changed it). The pump stops
// while it updates; if an update fails, the old program keeps running.
// (ArduinoOTA on port 3232 is there too, for the Arduino IDE's network port.)
//
// Calibration copy (1.7): the app also keeps its calibration here (soil sensor and
// pump rate), so a new laptop, or the person you give it to, loads it instead of
// calibrating again. The board only stores it; it survives power cuts, updates and
// the wipe.
//
// Wipe for the next person (1.8): the app's "Wipe the plant waterer" (/wifi?forget=1)
// erases everything saved on the board (Wi-Fi name and password, app key, watering
// settings and plan, when it last watered) except the calibration copy, then restarts
// into setup mode. It erases the whole settings area of the flash, not just the entries,
// so no old copy is left behind, including the Wi-Fi password the ESP32's Wi-Fi driver
// kept by itself before 1.8. From 1.8 the driver keeps none (WiFi.persistent(false)):
// this program's own record is the only copy.
//
// Changing the key (1.9): /key?new=... (with the current key, like every request) saves a
// new key, the app's password for this board, and uses it straight away, for the app and
// for Wi-Fi uploads. The wipe sets it back to the default.
//
// Readings kept for the app (2.0): every 5 minutes the board notes the soil, temperature,
// humidity and state, and keeps the last 4 days of them in memory. When the app was away
// (laptop asleep, logged out or closed), it fetches them (/log?since=N) and fills in the
// gap. Memory only: a restart, an update, the wipe or a power cut starts it afresh.
//
// The wipe leaves no copy of your Wi-Fi details (2.1): it also erases the spare program slot
// and the crash-dump area. Wi-Fi updates alternate between two program slots, so the program
// before the last update is still in the other one, and a program installed by USB may have
// your Wi-Fi name and password built in. The program running now can't erase itself: if it
// has them built in, /status says "baked":true and the app asks you to reinstall it first.
//
// One tidy-up when a new program first starts (2.2): after an update from the app or a USB
// upload, before joining the Wi-Fi, it removes every copy of the Wi-Fi details it doesn't need:
// the spare program slot (the previous program), the crash-dump area, the copy the ESP32's
// Wi-Fi driver kept before 1.8, the details of a finished Wi-Fi change, and old values the
// flash still holds after a setting changed (the settings area only marks them deleted until
// it reuses the space). It copies the current settings, erases the whole settings area and
// writes them back, then notes the program's version so it happens once. It keeps the one
// copy it needs: the Wi-Fi name and password it joins with, so it rejoins after a power cut.
//
// Wiring
//   Soil sensor  VCC -> 3V3, GND -> GND, AOUT -> GPIO34
//   DHT22        +   -> 3V3, -   -> GND, out  -> GPIO4
//   L298N        IN1 -> GPIO25, IN2 -> GPIO26, ENA jumper cap ON
//   Power        L298N 12V jumper ON; L298N 5V -> ESP32 VIN; all GNDs joined.
//                NEVER put 12 V on the ESP32.
//
// Arduino IDE: Boards Manager -> "esp32 by Espressif Systems"; board "ESP32 Dev Module".
// Library: "DHT sensor library" by Adafruit.

#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <Update.h>
#include <Preferences.h>
#include <nvs_flash.h>
#include <esp_ota_ops.h>
#include <esp_partition.h>
#include <vector>
#include <DHT.h>
#if __has_include("arduino_secrets.h")
#include "arduino_secrets.h"   // optional: WIFI_SSID, WIFI_PASS, API_KEY
#endif
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASS
#define WIFI_PASS ""
#endif
#ifndef API_KEY
#define API_KEY "plants"
#endif
// Wi-Fi details built into this program from arduino_secrets.h (a USB upload): the wipe can't remove those,
// only installing another program can, so the app is told (2.1).
const bool BAKED = sizeof(WIFI_SSID) > 1 || sizeof(WIFI_PASS) > 1;

const char* FW = "giga-waterer/esp32-2.2";   // "giga-waterer" lets the app recognise it
const char* HOSTNAME = "plantwaterer";        // http://plantwaterer.local
const uint16_t OTA_PORT = 3232;               // Wi-Fi uploads (ArduinoOTA)

// ---- Pins ----
const int SOIL    = 34;   // ADC1 (ADC2 pins stop working while Wi-Fi is on)
const int IN1     = 25;   // PWM
const int IN2     = 26;
const int DHT_PIN = 4;
const int LED     = 2;    // the board's blue LED

// ---- Settings (the app sends these; the board saves them, so they survive a power cut) ----
// Soil readings are scaled to 0-1023 like the GIGA's. The capacitive sensor on 3.3 V reads about 640 in air
// and 0 in water here, so the default DRY is 385 (40 % moisture), not the GIGA's 640.
struct Config {
  int           dry      = 385;      // readings above this = dry
  unsigned long holdMs   = 0;        // how long soil must stay dry before watering
  unsigned long pumpMs   = 30000;    // one watering
  unsigned long soakMs   = 300000;   // wait after watering before checking again
  int           speed    = 255;      // 0-255
  float         maxTemp  = 35.0;     // no automatic watering above this (deg C)
  int           maxTries = 3;        // waterings in a row before giving up
  bool          autoOn   = false;    // automatic watering on/off (master switch): off until the app's plan turns it on
  // added in 1.5 (kept after the older fields, so settings saved by 1.4 still load)
  unsigned long everyMin = 0;        // water every this many minutes (0 = no schedule)
  bool          sensorOn = true;     // water when the soil sensor says dry
} cfg;

const int           HYST          = 15;      // soil must fall this far below DRY to count as wet again
const unsigned long HOLD_GRACE_MS = 700;     // hand pumping stops this long after the last button message
const unsigned long HOLD_MAX_MS   = 60000;   // longest single press
const unsigned long RUN_MAX_MS    = 900000;  // longest timed run: 15 min (a big watering with a slow pump)

// ---- State ----
enum State { WET, DRY_WAIT, WATERING, SOAK, LOCKOUT };
const char* STATE_NAMES[] = { "wet", "dry_wait", "watering", "soak", "lockout" };
State state = WET;
unsigned long drySince = 0, soakStart = 0;
int tries = 0;

DHT dht(DHT_PIN, DHT22);
float soilAvg = -1;
int soilRaw = 0;
float temp = NAN, hum = NAN;
unsigned long lastSoilRead = 0, lastDhtRead = 0, lastDhtOk = 0, lastIpPrint = 0;

bool pumping = false;
char pumpSrc = '-';            // 'A' auto (soil dry), 'S' schedule, 'H' hold button, 'M' timed manual run
int pumpDir = 1;
unsigned long pumpStart = 0, pumpUntil = 0;
int soilAtStart = 0;

// The last 16 pump runs, so the app can log them even if it was away for a moment.
struct Ev { unsigned long seq, endMs, durMs; int dir; char src; int soilBefore; };
const int NEV = 16;
Ev pumpLog[NEV];
unsigned long evSeq = 0;

// The last 4 days of readings, one every 5 minutes (2.0): 1152 x 12 bytes, about 14 KB of memory.
struct Rd { uint32_t ms; uint16_t soil10; int16_t temp100; uint16_t hum10; uint8_t st, pumping; };
const int NRD = 4 * 24 * 12;
const unsigned long RD_EVERY_MS = 5UL * 60000;
const int16_t T_NONE = INT16_MIN;        // the DHT22 wasn't answering
const uint16_t H_NONE = 0xFFFF;
Rd rdLog[NRD];

// One saved setting, copied while the settings area is erased and written back (2.2)
struct NvItem { char key[16]; nvs_type_t type; uint64_t num; std::vector<uint8_t> data; };
unsigned long rdSeq = 0, lastRd = 0;

WebServer server(80);
DNSServer dns;
Preferences prefs;

String netSsid, netPass, apiKey;
const char* AP_NAME = "Plant-Waterer-Setup";
const char* AP_PASS = "plantsetup";
bool setupMode = false, everConnected = false, mdnsOn = false, otaOn = false;
unsigned long wifiStart = 0, lostSince = 0, setupSince = 0;
String apOptions;          // <option>s for the setup page, from the last scan
String apJson;             // the same networks as JSON, for the laptop app

// Defined further down, used earlier (declared here so the order of the file doesn't matter)
String arg(const char* key);
void sendJson(int code, const String& body);

// ---------------------------------------------------------------- pump
// IN1 is always driven by PWM (0 = off), so it never switches between PWM and digital.
void motorOff() {
  analogWrite(IN1, 0);
  digitalWrite(IN2, LOW);
}

void motorOn(int dir, int speed) {
  if (dir >= 0) {               // forward: IN2 low, PWM on IN1
    digitalWrite(IN2, LOW);
    analogWrite(IN1, speed);
  } else {                      // reverse: IN2 high, inverted PWM on IN1
    digitalWrite(IN2, HIGH);
    analogWrite(IN1, 255 - speed);
  }
}

void stopPump() {
  if (!pumping) return;
  motorOff();
  pumping = false;
  Ev& e = pumpLog[evSeq % NEV];
  evSeq++;
  e.seq = evSeq;
  e.endMs = millis();
  e.durMs = e.endMs - pumpStart;
  e.dir = pumpDir;
  e.src = pumpSrc;
  e.soilBefore = soilAtStart;
  pumpSrc = '-';
}

void startPump(int dir, int speed, unsigned long ms, char src) {
  if (pumping) stopPump();
  pumping = true;
  pumpSrc = src;
  pumpDir = dir >= 0 ? 1 : -1;
  pumpStart = millis();
  pumpUntil = pumpStart + ms;
  soilAtStart = (int)soilAvg;
  motorOn(pumpDir, speed);
}

void pumpTick() {
  if (!pumping) return;
  unsigned long now = millis();
  if ((long)(now - pumpUntil) >= 0) stopPump();
  else if (pumpSrc == 'H' && now - pumpStart > HOLD_MAX_MS) stopPump();
}

// ---------------------------------------------------------------- sensors
int readSoil() {
  long sum = 0;
  for (int i = 0; i < 16; i++) sum += analogRead(SOIL);   // the ESP32's ADC is noisy: average 16
  return (int)(sum / 16 / 4);                              // 0-4095 -> 0-1023, same scale as the GIGA
}

void readSensors() {
  unsigned long now = millis();
  if (now - lastSoilRead >= 250) {
    lastSoilRead = now;
    soilRaw = readSoil();
    soilAvg = soilAvg < 0 ? soilRaw : soilAvg * 0.9 + soilRaw * 0.1;   // smooths out noise
  }
  if (now - lastDhtRead >= 2500) {
    lastDhtRead = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) { temp = t; hum = h; lastDhtOk = now; }
    else if (now - lastDhtOk > 15000) { temp = NAN; hum = NAN; }   // tells the app the DHT22 stopped answering
  }
}

// ---------------------------------------------------------------- readings kept for the app (2.0)
void recordTick() {
  unsigned long now = millis();
  if (now < 60000 || soilAvg < 0) return;                    // let the sensors settle after power-on
  if (rdSeq > 0 && now - lastRd < RD_EVERY_MS) return;
  lastRd = now;
  Rd& r = rdLog[rdSeq % NRD];
  rdSeq++;
  r.ms = now;
  r.soil10 = (uint16_t)lroundf(soilAvg * 10);
  r.temp100 = isnan(temp) ? T_NONE : (int16_t)lroundf(temp * 100);
  r.hum10 = isnan(hum) ? H_NONE : (uint16_t)lroundf(hum * 10);
  r.st = (uint8_t)state;
  r.pumping = pumping ? 1 : 0;
}

// /log?since=N&n=M: the kept readings after number N, oldest first, at most 120 at a time.
// Each is [number, seconds ago, soil, temp, hum, state, pumping]; "seconds ago" is counted
// here, so the app needn't know when the board started.
String logJson(unsigned long since, long n) {
  unsigned long now = millis();
  unsigned long from = rdSeq > (unsigned long)NRD ? rdSeq - NRD + 1 : 1;
  if (since + 1 > from) from = since + 1;
  unsigned long to = rdSeq;
  if (n <= 0 || n > 120) n = 120;
  if (to >= from && to - from + 1 > (unsigned long)n) to = from + n - 1;
  String s;
  s.reserve(64 + (to >= from ? (to - from + 1) * 48 : 0));
  s = "{\"last\":" + String(rdSeq) + ",\"every_s\":" + String(RD_EVERY_MS / 1000) + ",\"r\":[";
  for (unsigned long q = from; q <= to; q++) {
    Rd& r = rdLog[(q - 1) % NRD];
    if (q > from) s += ",";
    s += "[" + String(q) + "," + String((uint32_t)((uint32_t)now - r.ms) / 1000) + "," + String(r.soil10 / 10.0, 1) + ",";
    s += (r.temp100 == T_NONE ? String("null") : String(r.temp100 / 100.0, 2)) + ",";
    s += (r.hum10 == H_NONE ? String("null") : String(r.hum10 / 10.0, 1)) + ",";
    s += "\"" + String(STATE_NAMES[r.st < 5 ? r.st : 0]) + "\"," + String(r.pumping) + "]";
  }
  s += "]}";
  return s;
}

// ---------------------------------------------------------------- watering on a schedule
// Times are in millis() since power-on, as signed 64-bit so "before power-on" works too.
int64_t lastAutoMs = 0;          // when the last automatic watering started
bool    lastAutoKnown = false;   // false while waiting for the internet time to place the saved one
time_t  savedLastEpoch = 0;      // the same moment in real time, kept in flash across power cuts
bool    ntpOn = false;

bool clockOk() { return time(nullptr) > 1700000000; }   // the internet time has arrived

void loadSchedule() {
  prefs.begin("waterer", true);
  savedLastEpoch = (time_t)prefs.getLong64("lastw", 0);
  prefs.end();
  if (savedLastEpoch == 0) lastAutoKnown = true;     // nothing saved: count from power-on
}

void markAutoWatering() {        // an automatic watering (soil dry, or the schedule) starts now
  lastAutoMs = (int64_t)millis();
  lastAutoKnown = true;
  if (clockOk()) {
    savedLastEpoch = time(nullptr);
    prefs.begin("waterer", false);
    prefs.putLong64("lastw", (int64_t)savedLastEpoch);
    prefs.end();
  }
}

void scheduleTick() {
  if (lastAutoKnown) return;
  if (clockOk()) {               // place the saved time on this power-on's timeline
    lastAutoMs = (int64_t)millis() - (int64_t)(time(nullptr) - savedLastEpoch) * 1000;
    lastAutoKnown = true;
  } else if (millis() > 10UL * 60000) {
    lastAutoMs = 0;              // no internet time after 10 minutes: count from power-on instead
    lastAutoKnown = true;
  }
}

int64_t scheduleLeftMs() {       // until the next scheduled watering; -1 = no schedule (or not known yet)
  if (!cfg.everyMin || !lastAutoKnown) return -1;
  int64_t left = lastAutoMs + (int64_t)cfg.everyMin * 60000 - (int64_t)millis();
  return left < 0 ? 0 : left;
}

// ---------------------------------------------------------------- automatic watering
void controlTick() {
  unsigned long now = millis();
  bool dry = soilAvg > cfg.dry;
  bool wet = soilAvg < cfg.dry - HYST;
  bool hot = !isnan(temp) && temp > cfg.maxTemp;

  // the schedule: one watering every N days, whatever the sensor says (not while stopped for an empty bag)
  if (cfg.autoOn && !hot && !pumping && state != WATERING && state != SOAK && state != LOCKOUT &&
      scheduleLeftMs() == 0) {
    startPump(1, cfg.speed, cfg.pumpMs, 'S');
    markAutoWatering();
    tries = 1;
    state = WATERING;
    return;
  }

  switch (state) {
    case WET:
      if (dry) { state = DRY_WAIT; drySince = now; }
      break;
    case DRY_WAIT:
      if (wet) { state = WET; tries = 0; }
      else if (cfg.autoOn && cfg.sensorOn && !hot && !pumping && now - drySince >= cfg.holdMs) {
        startPump(1, cfg.speed, cfg.pumpMs, 'A');
        markAutoWatering();
        tries = 1;
        state = WATERING;
      }
      break;
    case WATERING:
      if (!pumping || (pumpSrc != 'A' && pumpSrc != 'S')) { state = SOAK; soakStart = now; }
      break;
    case SOAK:
      if (now - soakStart >= cfg.soakMs) {
        if (!dry) { state = WET; tries = 0; }
        else if (!cfg.sensorOn || !cfg.autoOn) { state = DRY_WAIT; drySince = now; }   // schedule only, or off: no extra waterings
        else if (tries >= cfg.maxTries) state = LOCKOUT;
        else if (cfg.autoOn && !hot && !pumping) {
          startPump(1, cfg.speed, cfg.pumpMs, 'A');
          tries++;
          state = WATERING;
        } else { state = DRY_WAIT; drySince = now; }
      }
      break;
    case LOCKOUT:                                  // paused: ends when the soil is wet, on Resume, or when watering is off
      if (wet) { state = WET; tries = 0; }
      else if (!cfg.autoOn) { state = DRY_WAIT; drySince = now; tries = 0; }
      break;
  }
}

void ledTick() {
  unsigned long now = millis();
  if (state == LOCKOUT) digitalWrite(LED, (now / 150) % 2);          // fast flash: watering paused, check the water
  else if (setupMode)   digitalWrite(LED, (now / 500) % 2);          // slow blink: waiting for Wi-Fi setup
  else                  digitalWrite(LED, LOW);
}

// ---------------------------------------------------------------- saved Wi-Fi details
// A saved record wins (an empty name in it means "go to setup mode");
// with no record at all, fall back to arduino_secrets.h.
bool wifiSaved = false;                     // false: these came from arduino_secrets.h (saved once they work)
bool wifiTrial = false;                     // trying a Wi-Fi the app just sent; the old one stays saved until it works
String wifiFail;                            // the last Wi-Fi the app sent that didn't work (shown in the app)

void loadWifiDetails() {
  prefs.begin("waterer", false);
  bool have = prefs.getBool("set", false);
  wifiSaved = have;
  netSsid = have ? prefs.getString("ssid", "") : String(WIFI_SSID);
  netPass = have ? prefs.getString("pass", "") : String(WIFI_PASS);
  apiKey  = prefs.getString("key", API_KEY);
  wifiFail = prefs.getString("tfail", "");
  if (prefs.getBool("trial", false)) {      // the app sent a new Wi-Fi: try it once (a restart goes back)
    prefs.putBool("trial", false);
    netSsid = prefs.getString("tssid", "");
    netPass = prefs.getString("tpass", "");
    prefs.remove("tssid");                  // only needed for this one try: if it works they're saved as the Wi-Fi
    prefs.remove("tpass");
    wifiTrial = netSsid.length() > 0;
  }
  prefs.end();
  if (netSsid == "your-wifi-name") netSsid = "";
  if (apiKey.length() == 0) apiKey = API_KEY;
}

void saveWifiDetails(const String& ssid, const String& pass, const String& key) {
  prefs.begin("waterer", false);
  prefs.putBool("set", true);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  prefs.putString("key", key);
  prefs.end();
}

void saveWifiTrial(const String& ssid, const String& pass) {
  prefs.begin("waterer", false);
  prefs.putString("tssid", ssid);
  prefs.putString("tpass", pass);
  prefs.putBool("trial", true);
  prefs.end();
}

void setWifiFail(const String& ssid) {
  wifiFail = ssid;
  prefs.begin("waterer", false);
  prefs.putString("tfail", ssid);
  prefs.end();
}

// ---------------------------------------------------------------- calibration copy (1.7)
const size_t CAL_MAX = 3000;               // bytes of JSON from the app
unsigned long calTs = 0;                   // when it was calibrated (Unix seconds, from the app); 0 = never

void loadCalTs() {
  prefs.begin("waterer", true);
  calTs = prefs.getULong("calts", 0);
  prefs.end();
}

void handleCalib() {                       // GET /calib: the stored copy. POST /calib?ts=..: store the app's.
  if (server.method() == HTTP_POST) {
    String body = server.arg("plain");
    body.trim();
    unsigned long ts = strtoul(arg("ts").c_str(), nullptr, 10);
    if (ts == 0 || body.length() < 2 || body.length() > CAL_MAX || body[0] != '{' || body[body.length() - 1] != '}') {
      sendJson(400, "{\"error\":\"send the calibration as JSON (at most 3000 bytes), with ?ts=\"}");
      return;
    }
    prefs.begin("waterer", false);
    bool ok = prefs.putString("cal", body) == body.length();
    if (ok) ok = prefs.putULong("calts", ts) > 0;
    prefs.end();
    if (ok) calTs = ts;
    sendJson(ok ? 200 : 500, ok ? "{\"ok\":true,\"calib_ts\":" + String(calTs) + "}" : String("{\"error\":\"couldn't save it\"}"));
  } else {
    prefs.begin("waterer", true);
    String body = prefs.getString("cal", "");
    prefs.end();
    sendJson(200, "{\"calib_ts\":" + String(calTs) + ",\"calib\":" + (body.length() ? body : String("null")) + "}");
  }
}

// Erase a whole flash partition, 64 KB at a time, letting the system's own tasks run in between.
bool erasePartition(const esp_partition_t* p) {
  if (!p) return false;
  for (size_t off = 0; off < p->size; off += 0x10000) {
    size_t n = p->size - off < 0x10000 ? p->size - off : 0x10000;
    if (esp_partition_erase_range(p, off, n) != ESP_OK) return false;
    delay(1);
  }
  return true;
}

// Wipe for the next person: keep only the calibration copy. The Wi-Fi driver is switched off first so nothing
// has the settings area open, then the whole area is erased (no leftovers in the flash) and the copy put back.
void wipeForNextPerson() {
  stopPump();
  prefs.begin("waterer", true);
  String cal = prefs.getString("cal", "");
  unsigned long ts = prefs.getULong("calts", 0);
  prefs.end();
  WiFi.mode(WIFI_OFF);
  delay(200);
  // the spare program slot (the program before the last update) and any crash dump: no old copy of anything (2.1)
  const esp_partition_t* run = esp_ota_get_running_partition();
  const esp_partition_t* spare = esp_ota_get_next_update_partition(NULL);
  bool spareOk = spare && spare != run && erasePartition(spare);
  erasePartition(esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_COREDUMP, NULL));
  Serial.println(spareOk ? "Erased the spare program slot" : "Couldn't erase the spare program slot");
  bool erased = nvs_flash_erase() == ESP_OK;
  nvs_flash_init();
  prefs.begin("waterer", false);
  if (!erased) prefs.clear();              // couldn't erase the area: at least delete every entry
  if (cal.length()) { prefs.putString("cal", cal); prefs.putULong("calts", ts); }
  prefs.putBool("set", true);               // an empty Wi-Fi on purpose: setup mode, never arduino_secrets.h
  prefs.putString("ssid", "");
  prefs.putString("pass", "");
  prefs.putString("fwran", FW);             // this program has nothing left to tidy (2.2)
  prefs.end();
  Serial.println(erased ? "Wiped: everything but the calibration copy" : "Wiped the entries (the area couldn't be erased)");
}

// ---------------------------------------------------------------- tidy up once per program (2.2)

bool readNv(nvs_handle_t h, NvItem& e) {
  switch (e.type) {
    case NVS_TYPE_U8:  { uint8_t v;  if (nvs_get_u8(h, e.key, &v)  != ESP_OK) return false; e.num = v; return true; }
    case NVS_TYPE_I8:  { int8_t v;   if (nvs_get_i8(h, e.key, &v)  != ESP_OK) return false; e.num = (uint64_t)(int64_t)v; return true; }
    case NVS_TYPE_U16: { uint16_t v; if (nvs_get_u16(h, e.key, &v) != ESP_OK) return false; e.num = v; return true; }
    case NVS_TYPE_I16: { int16_t v;  if (nvs_get_i16(h, e.key, &v) != ESP_OK) return false; e.num = (uint64_t)(int64_t)v; return true; }
    case NVS_TYPE_U32: { uint32_t v; if (nvs_get_u32(h, e.key, &v) != ESP_OK) return false; e.num = v; return true; }
    case NVS_TYPE_I32: { int32_t v;  if (nvs_get_i32(h, e.key, &v) != ESP_OK) return false; e.num = (uint64_t)(int64_t)v; return true; }
    case NVS_TYPE_U64: { uint64_t v; if (nvs_get_u64(h, e.key, &v) != ESP_OK) return false; e.num = v; return true; }
    case NVS_TYPE_I64: { int64_t v;  if (nvs_get_i64(h, e.key, &v) != ESP_OK) return false; e.num = (uint64_t)v; return true; }
    case NVS_TYPE_STR: {
      size_t n = 0;
      if (nvs_get_str(h, e.key, NULL, &n) != ESP_OK) return false;
      e.data.assign(n ? n : 1, 0);
      return n == 0 || nvs_get_str(h, e.key, (char*)e.data.data(), &n) == ESP_OK;
    }
    case NVS_TYPE_BLOB: {
      size_t n = 0;
      if (nvs_get_blob(h, e.key, NULL, &n) != ESP_OK) return false;
      e.data.assign(n, 0);
      return n == 0 || nvs_get_blob(h, e.key, e.data.data(), &n) == ESP_OK;
    }
    default: return false;
  }
}

bool writeNv(nvs_handle_t h, const NvItem& e) {
  switch (e.type) {
    case NVS_TYPE_U8:   return nvs_set_u8(h, e.key, (uint8_t)e.num) == ESP_OK;
    case NVS_TYPE_I8:   return nvs_set_i8(h, e.key, (int8_t)(int64_t)e.num) == ESP_OK;
    case NVS_TYPE_U16:  return nvs_set_u16(h, e.key, (uint16_t)e.num) == ESP_OK;
    case NVS_TYPE_I16:  return nvs_set_i16(h, e.key, (int16_t)(int64_t)e.num) == ESP_OK;
    case NVS_TYPE_U32:  return nvs_set_u32(h, e.key, (uint32_t)e.num) == ESP_OK;
    case NVS_TYPE_I32:  return nvs_set_i32(h, e.key, (int32_t)(int64_t)e.num) == ESP_OK;
    case NVS_TYPE_U64:  return nvs_set_u64(h, e.key, e.num) == ESP_OK;
    case NVS_TYPE_I64:  return nvs_set_i64(h, e.key, (int64_t)e.num) == ESP_OK;
    case NVS_TYPE_STR:  return nvs_set_str(h, e.key, (const char*)e.data.data()) == ESP_OK;
    case NVS_TYPE_BLOB: return nvs_set_blob(h, e.key, e.data.data(), e.data.size()) == ESP_OK;
    default: return false;
  }
}

void tidyOnce() {
  prefs.begin("waterer", true);
  String ran = prefs.getString("fwran", "");
  prefs.end();
  if (ran == FW) return;
  Serial.println("New program: removing old copies of the Wi-Fi details (once)...");
  const esp_partition_t* run = esp_ota_get_running_partition();
  const esp_partition_t* spare = esp_ota_get_next_update_partition(NULL);
  if (spare && spare != run) erasePartition(spare);
  erasePartition(esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_COREDUMP, NULL));

  // copy this program's settings, erase the whole settings area, write them back
  std::vector<NvItem> items;
  bool ok = true, trial = false;
  nvs_handle_t h;
  if (nvs_open("waterer", NVS_READONLY, &h) == ESP_OK) {
    nvs_iterator_t it = NULL;
    esp_err_t res = nvs_entry_find(NVS_DEFAULT_PART_NAME, "waterer", NVS_TYPE_ANY, &it);
    while (res == ESP_OK) {
      nvs_entry_info_t info;
      nvs_entry_info(it, &info);
      NvItem e;
      strncpy(e.key, info.key, sizeof(e.key) - 1);
      e.key[sizeof(e.key) - 1] = 0;
      e.type = info.type;
      e.num = 0;
      if (readNv(h, e)) {
        if (!strcmp(e.key, "trial") && e.num) trial = true;
        items.push_back(e);
      } else ok = false;
      res = nvs_entry_next(&it);
    }
    nvs_release_iterator(it);
    nvs_close(h);
  }
  if (ok) {                                 // never erase what couldn't be copied
    bool erased = nvs_flash_erase() == ESP_OK;
    nvs_flash_init();
    if (erased && nvs_open("waterer", NVS_READWRITE, &h) == ESP_OK) {
      for (auto& e : items) {
        if (!strcmp(e.key, "fwran")) continue;
        if (!trial && (!strcmp(e.key, "tssid") || !strcmp(e.key, "tpass"))) continue;   // a finished Wi-Fi change
        if (!writeNv(h, e)) ok = false;
      }
      nvs_commit(h);
      nvs_close(h);
    } else ok = false;
  }
  prefs.begin("waterer", false);
  prefs.putString("fwran", FW);
  prefs.end();
  Serial.println(ok ? "Tidied: only the Wi-Fi details it joins with are left." : "Tidied what it could.");
}

void restart() {
  Serial.println("Restarting...");
  delay(300);
  ESP.restart();
}

String htmlEsc(const String& in) {
  String o;
  for (unsigned i = 0; i < in.length(); i++) {
    char ch = in[i];
    if (ch == '&') o += "&amp;"; else if (ch == '<') o += "&lt;";
    else if (ch == '>') o += "&gt;"; else if (ch == '"') o += "&quot;"; else o += ch;
  }
  return o;
}

String jsonEsc(const String& in) {
  String o;
  for (unsigned i = 0; i < in.length(); i++) {
    char ch = in[i];
    if (ch == '"' || ch == '\\') o += '\\';
    if ((unsigned char)ch >= 0x20) o += ch;
  }
  return o;
}

// ---------------------------------------------------------------- Wi-Fi
void startWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);                   // no Wi-Fi power saving: it runs on the adapter, and answers the app promptly
  WiFi.setHostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  Serial.print("Connecting to Wi-Fi ");
  Serial.println(netSsid);
  WiFi.begin(netSsid.c_str(), netPass.c_str());
  wifiStart = millis();
}

void startSetupMode() {
  if (pumping && pumpSrc == 'H') stopPump();
  Serial.println("Starting Wi-Fi setup mode: looking for networks...");
  WiFi.disconnect(true);
  WiFi.mode(WIFI_AP_STA);
  apOptions = "";
  apJson = "";
  int n = WiFi.scanNetworks();
  for (int i = 0; i < n && i < 40; i++) {
    String name = WiFi.SSID(i);
    if (name.length() == 0) continue;
    String opt = "<option value=\"" + htmlEsc(name) + "\">" + htmlEsc(name);
    if (apOptions.indexOf(opt) >= 0) continue;                 // same name on two channels
    int rssi = WiFi.RSSI(i);
    apOptions += opt + (rssi > -60 ? " (strong)" : rssi > -75 ? " (ok)" : " (weak)") + "</option>";
    apJson += String(apJson.length() ? "," : "") + "{\"ssid\":\"" + jsonEsc(name) + "\",\"rssi\":" + String(rssi) + "}";
  }
  WiFi.scanDelete();
  WiFi.softAP(AP_NAME, AP_PASS);
  dns.start(53, "*", WiFi.softAPIP());     // every name points here, so phones open the setup page by themselves
  setupMode = true;
  setupSince = millis();
  Serial.print("SETUP MODE: on a phone or laptop join the Wi-Fi \"");
  Serial.print(AP_NAME);
  Serial.print("\" (password ");
  Serial.print(AP_PASS);
  Serial.print("), then open http://");
  Serial.println(WiFi.softAPIP());
}

// ---------------------------------------------------------------- Wi-Fi uploads
void startOta() {
  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPort(OTA_PORT);
  ArduinoOTA.setPassword(apiKey.c_str());   // the same key as the app
  ArduinoOTA.setMdnsEnabled(false);         // wifiTick() advertises it with the rest
  ArduinoOTA.onStart([]() {
    stopPump();                             // never leave the pump running while the loop is paused
    motorOff();
    Serial.println("Wi-Fi upload starting (pump off)");
  });
  ArduinoOTA.onProgress([](unsigned int done, unsigned int total) {
    digitalWrite(LED, (done / 16384) % 2);  // the blue LED flickers while it uploads
  });
  ArduinoOTA.onEnd([]() { Serial.println("Wi-Fi upload done, restarting"); });
  ArduinoOTA.onError([](ota_error_t e) {
    Serial.print("Wi-Fi upload failed (error ");
    Serial.print((int)e);
    Serial.println("); the old program keeps running");
  });
  ArduinoOTA.begin();
  otaOn = true;
}

void wifiTick() {
  unsigned long now = millis();
  if (setupMode) {
    dns.processNextRequest();
    if (netSsid.length() && now - setupSince > 10UL * 60000) {
      Serial.println("Nobody used setup mode for 10 minutes; trying the saved Wi-Fi again.");
      restart();
    }
  } else if (WiFi.status() == WL_CONNECTED) {
    if (!everConnected || lostSince) {
      Serial.print("Connected. Open the app, or http://");
      Serial.print(HOSTNAME);
      Serial.print(".local, address: ");
      Serial.println(WiFi.localIP());
    }
    if (!wifiSaved || wifiTrial) {          // keep Wi-Fi details that work: from arduino_secrets.h (so an update
      saveWifiDetails(netSsid, netPass, apiKey);   // from the app keeps them) or just sent by the app
      if (wifiTrial) { Serial.println("The new Wi-Fi works: saved."); setWifiFail(""); }
      wifiSaved = true;
      wifiTrial = false;
    }
    if (!ntpOn) {                           // the time of day, so the schedule survives power cuts
      configTime(0, 0, "pool.ntp.org", "time.google.com");
      ntpOn = true;
    }
    everConnected = true;
    lostSince = 0;
    if (!otaOn) startOta();
    if (!mdnsOn && MDNS.begin(HOSTNAME)) {
      MDNS.addService("http", "tcp", 80);
      MDNS.enableArduino(OTA_PORT, true);  // lets the Arduino IDE list it as a network port
      mdnsOn = true;
    }
  } else {
    if (everConnected && !lostSince) lostSince = now;
    if (wifiTrial && !everConnected && now - wifiStart > 40000) {   // the Wi-Fi the app sent didn't work
      Serial.println("Couldn't join " + netSsid + ": going back to the Wi-Fi that worked.");
      setWifiFail(netSsid);
      restart();
    }
    // never joined since power-on: wrong password or a new home -> setup after ~1 minute.
    // was working before: probably the router restarting -> wait 5 minutes first.
    if (!everConnected && now - wifiStart > 60000) startSetupMode();
    else if (everConnected && lostSince && now - lostSince > 5UL * 60000) startSetupMode();
  }
  if (now - lastIpPrint >= 30000) {
    lastIpPrint = now;
    if (setupMode) {
      Serial.print("SETUP MODE: join \"");
      Serial.print(AP_NAME);
      Serial.print("\" (password ");
      Serial.print(AP_PASS);
      Serial.println(") and open http://192.168.4.1");
    } else {
      Serial.print("IP ");
      Serial.print(WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString() : String("0.0.0.0"));
      Serial.print("  soil ");
      Serial.print((int)soilAvg);
      Serial.print("  state ");
      Serial.println(STATE_NAMES[state]);
    }
  }
}

// ---------------------------------------------------------------- setup page (setup mode only)
const char* PAGE_TOP =
  "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\">"
  "<title>Plant waterer setup</title><style>"
  "body{font:16px/1.5 system-ui,sans-serif;max-width:440px;margin:24px auto;padding:0 16px;background:#F4F2EC;color:#17292C}"
  "h1{font-size:1.35rem;color:#2E6B3B}label{display:block;margin:14px 0 4px;font-weight:600}"
  "select,input{width:100%;font:inherit;padding:10px;border:1px solid #C9C2B2;border-radius:8px;box-sizing:border-box;background:#fff}"
  "button{margin-top:18px;width:100%;padding:13px;font:inherit;font-weight:600;color:#fff;background:#3E8E4F;border:0;border-radius:10px}"
  ".hint{color:#56676A;font-size:.9rem}.err{color:#B3362D;font-weight:600}.ok{background:#E3F1E4;padding:12px 14px;border-radius:10px}"
  "</style></head><body><h1>&#127793; Plant waterer Wi-Fi setup</h1>";

String setupPage(const String& msg) {
  String h = PAGE_TOP;
  h += "<p class=hint>Pick your home Wi-Fi and type its password. The waterer needs a <b>2.4 GHz</b> network: "
       "if your router shows two names, use the one ending in 2G or 2.4, not 5G.</p>";
  if (msg.length()) h += "<p class=err>" + msg + "</p>";
  h += "<form action=/save><label>Your Wi-Fi network</label>";
  if (apOptions.length()) {
    h += "<select name=pick onchange=\"o.style.display=this.value?'none':'block'\">" + apOptions +
         "<option value=\"\">Not listed: type the name</option></select>"
         "<input id=o name=other placeholder=\"Network name\" style=\"display:none;margin-top:8px\">";
  } else {
    h += "<input id=o name=other placeholder=\"Network name\">";
  }
  h += "<label>Wi-Fi password</label><input id=p name=pass type=password autocomplete=off>"
       "<label class=hint style=\"font-weight:400\"><input type=checkbox style=\"width:auto\" "
       "onclick=\"p.type=this.checked?'text':'password'\"> show password</label>"
       "<details><summary class=hint>Advanced</summary><label>App key</label><input name=key value=\"" + htmlEsc(apiKey) + "\">"
       "<p class=hint>Type the same word in the app's Settings if you change it.</p></details>"
       "<button>Save and connect</button></form></body></html>";
  return h;
}

String donePage(const String& ssid) {
  String h = PAGE_TOP;
  h += "<div class=ok><b>Saved.</b> The plant waterer is restarting and joining <b>" + htmlEsc(ssid) + "</b>.</div>"
       "<ol><li>Reconnect this phone or computer to your home Wi-Fi.</li>"
       "<li>Open the <b>Plant Waterer</b> app on your computer. It finds the waterer by itself within a minute "
       "(or press <b>Setup &rarr; Find my plant waterer</b>). On your Wi-Fi it is also "
       "<b>http://" + String(HOSTNAME) + ".local</b></li></ol>"
       "<p class=hint>If the blue light starts blinking again after about a minute, the password was wrong: "
       "join <b>" + String(AP_NAME) + "</b> again and retry.</p></body></html>";
  return h;
}

// ---------------------------------------------------------------- HTTP API (same as the GIGA's)
String num(float v, int digits) {
  if (isnan(v)) return "null";
  return String(v, digits);
}

String statusJson() {
  unsigned long now = millis();
  bool dry = soilAvg > cfg.dry;
  String s = "{";
  s += "\"id\":\"giga-waterer\",\"fw\":\"" + String(FW) + "\",\"board\":\"esp32\"";
  s += ",\"uptime_ms\":" + String(now);
  s += ",\"soil\":" + num(soilAvg, 1);
  s += ",\"soil_raw\":" + String(soilRaw);
  s += ",\"temp\":" + num(temp, 2);
  s += ",\"hum\":" + num(hum, 1);
  s += ",\"state\":\"" + String(STATE_NAMES[state]) + "\"";
  s += ",\"dry\":" + String(dry ? "true" : "false");
  s += ",\"dry_for_ms\":" + String(state == DRY_WAIT ? now - drySince : 0);
  s += ",\"tries\":" + String(tries);
  s += ",\"pumping\":" + String(pumping ? "true" : "false");
  s += ",\"pump_src\":\"" + String(pumpSrc) + "\"";
  s += ",\"pump_dir\":" + String(pumpDir);
  s += ",\"pump_left_ms\":" + String(pumping ? (long)(pumpUntil - now) : 0L);
  s += ",\"last_seq\":" + String(evSeq);
  s += ",\"rssi\":" + String(WiFi.RSSI());
  s += ",\"wifi\":\"" + jsonEsc(netSsid) + "\"";
  s += ",\"wifi_fail\":\"" + jsonEsc(wifiFail) + "\"";
  s += ",\"clock\":" + String(clockOk() ? "true" : "false");
  s += ",\"calib_ts\":" + String(calTs);
  s += ",\"wipe\":3";                      // 1.8: everything but the calibration; 2.1: and the spare program slot
  s += ",\"baked\":" + String(BAKED ? "true" : "false");   // 2.1: Wi-Fi details built into this program
  s += ",\"tidy\":1";                      // 2.2: a new program removes old copies of them as it first starts
  s += ",\"keyset\":1";                    // 1.9: /key changes the key
  s += ",\"rd_seq\":" + String(rdSeq);       // 2.0: the newest reading kept for the app (/log)
  int64_t left = scheduleLeftMs();
  s += ",\"next_ms\":" + String(left < 0 ? -1L : (long)(left > 2000000000LL ? 2000000000LL : left));
  s += ",\"cfg\":{";
  s += "\"dry\":" + String(cfg.dry);
  s += ",\"hold_ms\":" + String(cfg.holdMs);
  s += ",\"pump_ms\":" + String(cfg.pumpMs);
  s += ",\"soak_ms\":" + String(cfg.soakMs);
  s += ",\"speed\":" + String(cfg.speed);
  s += ",\"max_temp\":" + num(cfg.maxTemp, 1);
  s += ",\"max_tries\":" + String(cfg.maxTries);
  s += ",\"auto\":" + String(cfg.autoOn ? "true" : "false");
  s += ",\"every_min\":" + String(cfg.everyMin);
  s += ",\"sensor\":" + String(cfg.sensorOn ? "true" : "false");
  s += ",\"run_max_ms\":" + String(RUN_MAX_MS);
  s += "}}";
  return s;
}

String eventsJson(unsigned long since) {
  String s = "{\"uptime_ms\":" + String(millis()) + ",\"events\":[";
  bool first = true;
  unsigned long from = evSeq > NEV ? evSeq - NEV + 1 : 1;
  if (since + 1 > from) from = since + 1;
  for (unsigned long q = from; q <= evSeq; q++) {
    Ev& e = pumpLog[(q - 1) % NEV];
    if (!first) s += ",";
    first = false;
    s += "{\"seq\":" + String(e.seq) + ",\"end_ms\":" + String(e.endMs) + ",\"dur_ms\":" + String(e.durMs);
    s += ",\"dir\":" + String(e.dir) + ",\"src\":\"" + String(e.src) + "\",\"soil_before\":" + String(e.soilBefore) + "}";
  }
  s += "]}";
  return s;
}

long clampL(long v, long lo, long hi) { return v < lo ? lo : (v > hi ? hi : v); }
String arg(const char* key) { return server.arg(key); }   // WebServer already decodes %xx and +

void loadConfig() {                        // the settings the app sent last, if any
  prefs.begin("waterer", true);
  size_t n = prefs.getBytesLength("cfg");    // 1.4 saved a shorter record: load what's there, defaults for the rest
  if (n >= offsetof(Config, everyMin) && n <= sizeof(cfg)) prefs.getBytes("cfg", &cfg, n);
  prefs.end();
}

void saveConfig() {
  prefs.begin("waterer", false);
  prefs.putBytes("cfg", &cfg, sizeof(cfg));
  prefs.end();
}

void applyConfig() {
  Config before;
  memcpy(&before, &cfg, sizeof(cfg));
  String v;
  if ((v = arg("dry")) != "")       cfg.dry = clampL(v.toInt(), 100, 1023);
  if ((v = arg("hold_ms")) != "")   cfg.holdMs = clampL(v.toInt(), 0, 7L * 24 * 3600000);
  if ((v = arg("pump_ms")) != "")   cfg.pumpMs = clampL(v.toInt(), 1000, RUN_MAX_MS);
  if ((v = arg("soak_ms")) != "")   cfg.soakMs = clampL(v.toInt(), 60000, 6L * 3600000);
  if ((v = arg("speed")) != "")     cfg.speed = clampL(v.toInt(), 60, 255);
  if ((v = arg("max_temp")) != "")  cfg.maxTemp = v.toFloat();
  if ((v = arg("max_tries")) != "") cfg.maxTries = clampL(v.toInt(), 1, 10);
  if ((v = arg("auto")) != "") {
    cfg.autoOn = v == "1";
    if (!cfg.autoOn && pumping && (pumpSrc == 'A' || pumpSrc == 'S')) stopPump();
  }
  if ((v = arg("sensor")) != "")    cfg.sensorOn = v == "1";
  if ((v = arg("every_min")) != "") {
    long m = v.toInt();
    cfg.everyMin = m <= 0 ? 0 : clampL(m, 60, 30L * 24 * 60);   // 1 hour to 30 days
    if (cfg.everyMin && !before.everyMin) markAutoWatering();      // a new schedule: first watering one interval from now
  }
  if (memcmp(&before, &cfg, sizeof(cfg)) != 0) saveConfig();   // only when something changed (saves flash wear)
}

void sendJson(int code, const String& body) { server.send(code, "application/json", body); }

// ---------------------------------------------------------------- new program from the app: POST /update?k=KEY
// The laptop sends the file to the board, so nothing has to get through the laptop's firewall.
bool updAuth = false, updOk = false;
String updErr;

void handleUpdateUpload() {                 // called for each piece of the file
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    updOk = false;
    updErr = "";
    updAuth = !setupMode && (apiKey.length() == 0 || server.arg("k") == apiKey);
    if (!updAuth) return;
    stopPump();
    motorOff();
    Serial.println("New program arriving over Wi-Fi (pump off)");
    if (!Update.begin(UPDATE_SIZE_UNKNOWN)) { updErr = Update.errorString(); return; }
    String md5 = server.arg("md5");
    if (md5.length() == 32) Update.setMD5(md5.c_str());
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (!updAuth || updErr.length()) return;
    if (Update.write(up.buf, up.currentSize) != up.currentSize) updErr = Update.errorString();
    digitalWrite(LED, (up.totalSize / 16384) % 2);   // the blue LED flickers while it arrives
  } else if (up.status == UPLOAD_FILE_END) {
    if (!updAuth) return;
    if (updErr.length()) { Update.abort(); return; }
    if (Update.end(true)) updOk = true;
    else updErr = Update.errorString();
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    if (updAuth) Update.abort();
    updErr = "the upload was cut off";
  }
}

void handleUpdateDone() {                   // after the whole file
  if (!updAuth) {
    sendJson(403, setupMode ? "{\"error\":\"not in setup mode\"}" : "{\"error\":\"wrong key\"}");
  } else if (!updOk) {
    Serial.println("New program rejected: " + updErr + "; the old one keeps running");
    sendJson(500, "{\"error\":\"" + jsonEsc(updErr.length() ? updErr : String("no file")) + "\"}");
  } else {
    Serial.println("New program saved, restarting");
    sendJson(200, "{\"ok\":true,\"next\":\"restarting\"}");
    delay(500);
    restart();
  }
}
void sendHtml(const String& body) { server.send(200, "text/html; charset=utf-8", body); }

void handleRequest() {
  String path = server.uri();

  if (setupMode) {                         // only the setup page while in setup mode
    if (path == "/save") {
      String ssid = arg("pick");
      if (ssid.length() == 0) ssid = arg("other");
      ssid.trim();
      String pass = arg("pass");
      String key = arg("key");
      key.trim();
      if (key.length() == 0) key = apiKey;
      if (ssid.length() == 0 || ssid.length() > 32) {
        sendHtml(setupPage("Choose a network, or type its name."));
      } else if (pass.length() > 63 || (pass.length() > 0 && pass.length() < 8)) {
        sendHtml(setupPage("Wi-Fi passwords are 8 to 63 characters. Check it and try again."));
      } else {
        saveWifiDetails(ssid, pass, key);
        sendHtml(donePage(ssid));
        delay(1500);
        restart();
      }
    } else if (path == "/status") {         // lets the laptop app see it's waiting for Wi-Fi
      sendJson(200, String("{\"fw\":\"") + FW + "\",\"board\":\"esp32\",\"setup\":true,\"networks\":[" + apJson + "]}");
    } else if (path == "/favicon.ico") {
      server.send(404, "text/plain", "");
    } else {
      sendHtml(setupPage(""));             // any address, so the phone's "sign in to network" pop-up shows it
    }
    return;
  }

  if (apiKey.length() > 0 && arg("k") != apiKey) {
    sendJson(403, "{\"error\":\"wrong key\"}");
  } else if (path == "/status") {
    sendJson(200, statusJson());
  } else if (path == "/events") {
    sendJson(200, eventsJson(arg("since").toInt()));
  } else if (path == "/log") {            // the readings kept for the app (2.0)
    sendJson(200, logJson(arg("since").toInt(), arg("n").toInt()));
  } else if (path == "/config") {
    applyConfig();
    sendJson(200, statusJson());
  } else if (path == "/key") {            // /key?new=...: a new key (1.9); this request carried the current one
    String nk = arg("new");
    bool ok = nk.length() >= 4 && nk.length() <= 32;
    for (unsigned i = 0; ok && i < nk.length(); i++) {
      char c = nk[i];
      ok = isalnum((unsigned char)c) || c == '.' || c == '-' || c == '_';
    }
    if (!ok) {
      sendJson(400, "{\"error\":\"the key must be 4 to 32 letters, numbers, dots, dashes or underscores\"}");
    } else {
      prefs.begin("waterer", false);
      prefs.putString("key", nk);
      prefs.end();
      apiKey = nk;
      ArduinoOTA.setPassword(apiKey.c_str());
      sendJson(200, "{\"ok\":true}");
    }
  } else if (path == "/hold") {           // call every ~250 ms while the button is held
    int dir = arg("dir") == "-1" ? -1 : 1;
    int speed = arg("speed") != "" ? clampL(arg("speed").toInt(), 60, 255) : cfg.speed;
    if (pumping && pumpSrc == 'H' && pumpDir == dir) {
      if (millis() - pumpStart < HOLD_MAX_MS) pumpUntil = millis() + HOLD_GRACE_MS;
    } else {
      startPump(dir, speed, HOLD_GRACE_MS, 'H');
    }
    sendJson(200, statusJson());
  } else if (path == "/run") {
    int dir = arg("dir") == "-1" ? -1 : 1;
    long ms = clampL(arg("ms").toInt(), 500, RUN_MAX_MS);
    startPump(dir, cfg.speed, ms, 'M');
    sendJson(200, statusJson());
  } else if (path == "/stop") {
    stopPump();
    sendJson(200, statusJson());
  } else if (path == "/reset") {
    tries = 0;
    state = soilAvg > cfg.dry ? DRY_WAIT : WET;
    drySince = millis();
    sendJson(200, statusJson());
  } else if (path == "/calib") {          // the app's calibration copy (1.7)
    handleCalib();
  } else if (path == "/wifi") {           // /wifi?forget=1: wipe everything but the calibration, restart into setup mode
    String ssid = arg("ssid");             // /wifi?ssid=..&pass=..: try another Wi-Fi; back to this one if it fails
    ssid.trim();
    String pass = arg("pass");
    if (arg("forget") == "1") {
      sendJson(200, "{\"ok\":true,\"next\":\"setup mode\",\"kept\":\"calibration\",\"spare\":\"erased\"}");
      delay(500);
      wipeForNextPerson();
      restart();
    } else if (ssid.length()) {
      if (ssid.length() > 32) sendJson(400, "{\"error\":\"Wi-Fi names are at most 32 characters\"}");
      else if (pass.length() > 63 || (pass.length() > 0 && pass.length() < 8))
        sendJson(400, "{\"error\":\"Wi-Fi passwords are 8 to 63 characters\"}");
      else {
        saveWifiTrial(ssid, pass);
        sendJson(200, "{\"ok\":true,\"next\":\"trying\",\"back_to\":\"" + jsonEsc(netSsid) + "\"}");
        Serial.println("Trying the Wi-Fi " + ssid + " from the app");
        delay(500);
        restart();
      }
    } else {
      sendJson(200, "{\"wifi\":\"" + jsonEsc(netSsid) + "\"}");
    }
  } else {
    sendJson(404, "{\"error\":\"try /status /events /log /config /hold /run /stop /reset /calib /wifi /update\"}");
  }
}

// ----------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  WiFi.persistent(false);                   // the Wi-Fi driver keeps no copy of the password: our record is the only one
  pinMode(IN2, OUTPUT);
  motorOff();
  tidyOnce();                               // a new program: remove old copies of the Wi-Fi details, once (2.2)
  pinMode(LED, OUTPUT);
  digitalWrite(LED, LOW);
  analogReadResolution(12);                 // 0-4095; the default 11 dB range reads up to ~3.1 V
  dht.begin();
  soilAvg = readSoil();
  loadWifiDetails();
  loadConfig();
  loadCalTs();
  loadSchedule();
  if (netSsid.length()) startWifi(); else startSetupMode();
  server.on("/update", HTTP_POST, handleUpdateDone, handleUpdateUpload);
  server.onNotFound(handleRequest);         // every other path goes through handleRequest()
  server.begin();                           // after Wi-Fi is on: starting it before can crash the ESP32
}

void loop() {
  readSensors();
  recordTick();
  pumpTick();
  scheduleTick();
  controlTick();
  server.handleClient();
  wifiTick();
  if (otaOn && !setupMode) ArduinoOTA.handle();
  ledTick();
}
