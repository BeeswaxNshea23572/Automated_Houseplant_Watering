// Plant waterer with Wi-Fi for the Arduino GIGA R1 WiFi
// Works with the laptop app in app/ (the "GIGA Waterer" dashboard).
//
// The GIGA does the watering by itself, even when the laptop is off:
//   1. soil reading rises above DRY            -> "dry"
//   2. it stays dry for HOLD minutes           -> pump runs forward for PUMP seconds
//   3. wait SOAK minutes; still dry?           -> water again (up to MAX_TRIES)
//   4. still dry after MAX_TRIES               -> stop, red LED on (tank empty? tube out?)
// The app changes these settings over Wi-Fi, and can run the pump by hand.
//
// Wiring (same as the build deck)
//   Soil sensor  VCC -> 3.3 V rail, GND -> GND rail, AOUT -> A0
//   DHT22        +   -> 3.3 V rail, -   -> GND rail, out  -> D2
//   L298N        IN1 -> D9 (PWM), IN2 -> D8, ENA jumper cap ON
//
// Wi-Fi setup: if the GIGA has no Wi-Fi saved (or can't join the saved one for
// about a minute) it makes its own network "Plant-Waterer-Setup" (password
// "plantsetup") and the blue light blinks. Join it from a phone or laptop, open
// http://192.168.3.1, pick your home Wi-Fi and type its password. It's saved in the
// GIGA's flash and survives power cuts. The app can send it back to setup mode.
//
// Optional: arduino_secrets.h (copy arduino_secrets.example.h) bakes in a Wi-Fi
// name and password instead. Leave it out for a build you give away.
// Needs the "DHT sensor library" by Adafruit.

#include <WiFi.h>
#include <DHT.h>
#include "FlashIAP.h"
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

const char* FW = "giga-waterer/1.2";

// ---- Pins ----
const int SOIL    = A0;
const int IN1     = 9;    // PWM
const int IN2     = 8;
const int DHT_PIN = 2;

// ---- Settings (the app overwrites these when it connects) ----
struct Config {
  int           dry      = 640;      // readings above this = dry
  unsigned long holdMs   = 0;        // how long soil must stay dry before watering
  unsigned long pumpMs   = 30000;    // one watering
  unsigned long soakMs   = 300000;   // wait after watering before checking again
  int           speed    = 255;      // 0-255
  float         maxTemp  = 35.0;     // no automatic watering above this (deg C)
  int           maxTries = 3;        // waterings in a row before giving up
  bool          autoOn   = true;     // automatic watering on/off
} cfg;

const int           HYST          = 15;      // soil must fall this far below DRY to count as wet again
const unsigned long HOLD_GRACE_MS = 700;     // hand pumping stops this long after the last button message
const unsigned long HOLD_MAX_MS   = 60000;   // longest single press
const unsigned long RUN_MAX_MS    = 120000;  // longest timed run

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
unsigned long lastSoilRead = 0, lastDhtRead = 0, lastDhtOk = 0, lastWifiCheck = 0, lastIpPrint = 0;

bool pumping = false;
char pumpSrc = '-';            // 'A' auto, 'H' hold button, 'M' timed manual run
int pumpDir = 1;
unsigned long pumpStart = 0, pumpUntil = 0;
int soilAtStart = 0;

// The last 16 pump runs, so the app can log them even if it was away for a moment.
struct Ev { unsigned long seq, endMs, durMs; int dir; char src; int soilBefore; };
const int NEV = 16;
Ev pumpLog[NEV];
unsigned long evSeq = 0;

WiFiServer server(80);

// ---- Wi-Fi details saved by the setup page, kept in the last block of flash ----
const uint32_t SAVED_MAGIC = 0x50574131;
struct Saved {
  uint32_t magic;
  char ssid[33];
  char pass[64];
  char key[33];
};
union SavedBuf { Saved s; uint8_t raw[256]; };   // 256 = a whole number of flash program units
SavedBuf saved;
char netSsid[33] = "", netPass[64] = "", apiKey[33] = "";
const char* AP_NAME = "Plant-Waterer-Setup";
const char* AP_PASS = "plantsetup";
mbed::FlashIAP flash;

bool setupMode = false, everConnected = false;
int wifiFails = 0;
unsigned long setupSince = 0;
String apOptions;          // <option>s for the setup page, from the last scan
String apJson;             // the same networks as JSON, for the laptop app

// ---------------------------------------------------------------- pump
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
void readSensors() {
  unsigned long now = millis();
  if (now - lastSoilRead >= 250) {
    lastSoilRead = now;
    soilRaw = analogRead(SOIL);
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

// ---------------------------------------------------------------- automatic watering
void controlTick() {
  unsigned long now = millis();
  bool dry = soilAvg > cfg.dry;
  bool wet = soilAvg < cfg.dry - HYST;
  bool hot = !isnan(temp) && temp > cfg.maxTemp;

  switch (state) {
    case WET:
      if (dry) { state = DRY_WAIT; drySince = now; }
      break;
    case DRY_WAIT:
      if (wet) { state = WET; tries = 0; }
      else if (cfg.autoOn && !hot && !pumping && now - drySince >= cfg.holdMs) {
        startPump(1, cfg.speed, cfg.pumpMs, 'A');
        tries = 1;
        state = WATERING;
      }
      break;
    case WATERING:
      if (!pumping || pumpSrc != 'A') { state = SOAK; soakStart = now; }
      break;
    case SOAK:
      if (now - soakStart >= cfg.soakMs) {
        if (!dry) { state = WET; tries = 0; }
        else if (tries >= cfg.maxTries) state = LOCKOUT;
        else if (cfg.autoOn && !hot && !pumping) {
          startPump(1, cfg.speed, cfg.pumpMs, 'A');
          tries++;
          state = WATERING;
        } else { state = DRY_WAIT; drySince = now; }
      }
      break;
    case LOCKOUT:
      if (wet) { state = WET; tries = 0; }
      break;
  }
  digitalWrite(LEDR, state == LOCKOUT ? LOW : HIGH);   // red LED is on when LOW
}

// ---------------------------------------------------------------- Wi-Fi
uint32_t savedAddr() {
  uint32_t end = flash.get_flash_start() + flash.get_flash_size();
  return end - flash.get_sector_size(end - 1);
}

// Saved record wins (an empty name in it means "go to setup mode");
// with no record at all, fall back to arduino_secrets.h.
void loadWifiDetails() {
  flash.init();
  flash.read(saved.raw, savedAddr(), sizeof(saved.raw));
  flash.deinit();
  const char* k = API_KEY;
  if (saved.s.magic == SAVED_MAGIC) {
    saved.s.ssid[32] = 0; saved.s.pass[63] = 0; saved.s.key[32] = 0;
    strncpy(netSsid, saved.s.ssid, 32);
    strncpy(netPass, saved.s.pass, 63);
    if (saved.s.key[0]) k = saved.s.key;
  } else if (strcmp(WIFI_SSID, "your-wifi-name") != 0) {
    strncpy(netSsid, WIFI_SSID, 32);
    strncpy(netPass, WIFI_PASS, 63);
  }
  strncpy(apiKey, k, 32);
}

bool saveWifiDetails(const String& ssid, const String& pass, const String& key) {
  memset(saved.raw, 0, sizeof(saved.raw));
  saved.s.magic = SAVED_MAGIC;
  strncpy(saved.s.ssid, ssid.c_str(), 32);
  strncpy(saved.s.pass, pass.c_str(), 63);
  strncpy(saved.s.key, key.c_str(), 32);
  flash.init();
  uint32_t a = savedAddr();
  int r = flash.erase(a, flash.get_sector_size(a));
  if (r == 0) r = flash.program(saved.raw, a, sizeof(saved.raw));
  flash.deinit();
  return r == 0;
}

void restart() {
  Serial.println("Restarting...");
  delay(300);
  NVIC_SystemReset();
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

void startSetupMode() {
  if (pumping && pumpSrc == 'H') stopPump();
  Serial.println("Starting Wi-Fi setup mode: looking for networks...");
  WiFi.disconnect();
  apOptions = "";
  apJson = "";
  int n = WiFi.scanNetworks();
  for (int i = 0; i < n && i < 40; i++) {
    String name = String(WiFi.SSID(i));
    if (name.length() == 0) continue;
    String opt = "<option value=\"" + htmlEsc(name) + "\">" + htmlEsc(name);
    if (apOptions.indexOf(opt) >= 0) continue;                 // same name on two channels
    int rssi = WiFi.RSSI(i);
    apOptions += opt + (rssi > -60 ? " (strong)" : rssi > -75 ? " (ok)" : " (weak)") + "</option>";
    apJson += String(apJson.length() ? "," : "") + "{\"ssid\":\"" + jsonEsc(name) + "\",\"rssi\":" + String(rssi) + "}";
  }
  int r = WiFi.beginAP(AP_NAME, AP_PASS);
  server.begin();
  setupMode = true;
  setupSince = millis();
  Serial.print("SETUP MODE (");
  Serial.print(r);
  Serial.print("): on a phone or laptop join the Wi-Fi \"");
  Serial.print(AP_NAME);
  Serial.print("\" (password ");
  Serial.print(AP_PASS);
  Serial.print("), then open http://");
  Serial.println(WiFi.localIP());
}

void connectWifi() {
  if (pumping && pumpSrc == 'H') stopPump();   // connecting blocks for a few seconds
  Serial.print("Connecting to Wi-Fi ");
  Serial.println(netSsid);
  WiFi.begin(netSsid, netPass);
  if (WiFi.status() == WL_CONNECTED) {
    server.begin();
    everConnected = true;
    wifiFails = 0;
    Serial.print("Connected. Open the app and use this address: ");
    Serial.println(WiFi.localIP());
  } else {
    wifiFails++;
    Serial.println("Wi-Fi failed; trying again in 10 s. Watering still works.");
    // never joined since power-on: wrong password or a new home -> setup after 3 tries.
    // was working before: probably the router restarting -> wait ~5 min first.
    if (wifiFails >= (everConnected ? 30 : 3)) startSetupMode();
  }
}

void wifiTick() {
  unsigned long now = millis();
  if (setupMode) {
    digitalWrite(LEDB, (now / 500) % 2 ? LOW : HIGH);          // blue blinks in setup mode
    if (netSsid[0] && now - setupSince > 10UL * 60000) {
      Serial.println("Nobody used setup mode for 10 minutes; trying the saved Wi-Fi again.");
      restart();
    }
  } else if (now - lastWifiCheck >= 10000) {
    lastWifiCheck = now;
    if (WiFi.status() != WL_CONNECTED) {
      if (netSsid[0]) connectWifi(); else startSetupMode();
    }
  }
  if (now - lastIpPrint >= 30000) {
    lastIpPrint = now;
    if (setupMode) {
      Serial.print("SETUP MODE: join \"");
      Serial.print(AP_NAME);
      Serial.print("\" (password ");
      Serial.print(AP_PASS);
      Serial.println(") and open http://192.168.3.1");
    } else {
      Serial.print("IP ");
      Serial.print(WiFi.localIP());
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
       "<li>Open the <b>GIGA Waterer</b> app on your computer. It finds the waterer by itself within a minute "
       "(or press <b>Settings &rarr; Find my GIGA</b>).</li></ol>"
       "<p class=hint>If the blue light starts blinking again after about a minute, the password was wrong: "
       "join <b>" + String(AP_NAME) + "</b> again and retry.</p></body></html>";
  return h;
}

// ---------------------------------------------------------------- HTTP API
String arg(const String& query, const char* key) {
  String q = "&" + query + "&";
  String k = "&" + String(key) + "=";
  int i = q.indexOf(k);
  if (i < 0) return "";
  int s = i + k.length();
  return q.substring(s, q.indexOf('&', s));
}

String urlDecode(const String& in) {
  String o;
  for (unsigned i = 0; i < in.length(); i++) {
    char ch = in[i];
    if (ch == '+') o += ' ';
    else if (ch == '%' && i + 2 < in.length()) {
      char hex[3] = { in[i + 1], in[i + 2], 0 };
      o += (char)strtol(hex, nullptr, 16);
      i += 2;
    } else o += ch;
  }
  return o;
}

String num(float v, int digits) {
  if (isnan(v)) return "null";
  return String(v, digits);
}

String statusJson() {
  unsigned long now = millis();
  bool dry = soilAvg > cfg.dry;
  String s = "{";
  s += "\"id\":\"giga-waterer\",\"fw\":\"" + String(FW) + "\"";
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
  s += ",\"pump_left_ms\":" + String(pumping ? (long)(pumpUntil - now) : 0);
  s += ",\"last_seq\":" + String(evSeq);
  s += ",\"rssi\":" + String(WiFi.RSSI());
  s += ",\"wifi\":\"" + jsonEsc(netSsid) + "\"";
  s += ",\"cfg\":{";
  s += "\"dry\":" + String(cfg.dry);
  s += ",\"hold_ms\":" + String(cfg.holdMs);
  s += ",\"pump_ms\":" + String(cfg.pumpMs);
  s += ",\"soak_ms\":" + String(cfg.soakMs);
  s += ",\"speed\":" + String(cfg.speed);
  s += ",\"max_temp\":" + num(cfg.maxTemp, 1);
  s += ",\"max_tries\":" + String(cfg.maxTries);
  s += ",\"auto\":" + String(cfg.autoOn ? "true" : "false");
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

void applyConfig(const String& q) {
  String v;
  if ((v = arg(q, "dry")) != "")       cfg.dry = clampL(v.toInt(), 100, 1023);
  if ((v = arg(q, "hold_ms")) != "")   cfg.holdMs = clampL(v.toInt(), 0, 7L * 24 * 3600000);
  if ((v = arg(q, "pump_ms")) != "")   cfg.pumpMs = clampL(v.toInt(), 1000, RUN_MAX_MS);
  if ((v = arg(q, "soak_ms")) != "")   cfg.soakMs = clampL(v.toInt(), 60000, 6L * 3600000);
  if ((v = arg(q, "speed")) != "")     cfg.speed = clampL(v.toInt(), 60, 255);
  if ((v = arg(q, "max_temp")) != "")  cfg.maxTemp = v.toFloat();
  if ((v = arg(q, "max_tries")) != "") cfg.maxTries = clampL(v.toInt(), 1, 10);
  if ((v = arg(q, "auto")) != "") {
    cfg.autoOn = v == "1";
    if (!cfg.autoOn && pumping && pumpSrc == 'A') stopPump();
  }
}

void sendTyped(WiFiClient& c, int code, const String& body, const char* type) {
  c.print("HTTP/1.1 ");
  c.print(code);
  c.print(code == 200 ? " OK" : (code == 403 ? " Forbidden" : " Not Found"));
  c.print("\r\nContent-Type: ");
  c.print(type);
  c.print("\r\nConnection: close\r\nContent-Length: ");
  c.print(body.length());
  c.print("\r\n\r\n");
  c.print(body);
}

void send(WiFiClient& c, int code, const String& body) { sendTyped(c, code, body, "application/json"); }
void sendHtml(WiFiClient& c, const String& body) { sendTyped(c, 200, body, "text/html; charset=utf-8"); }

void handleClient() {
  WiFiClient c = server.available();
  if (!c) return;
  String line = "";
  unsigned long t0 = millis();
  bool gotLine = false;
  while (c.connected() && millis() - t0 < 1000) {
    if (!c.available()) continue;
    char ch = c.read();
    if (ch == '\n') { gotLine = true; break; }
    if (ch != '\r' && line.length() < 900) line += ch;
  }
  // skip the rest of the request headers
  int blank = 0;
  t0 = millis();
  while (c.connected() && millis() - t0 < 300 && blank < 2) {
    if (!c.available()) continue;
    char ch = c.read();
    if (ch == '\n') blank++;
    else if (ch != '\r') blank = 0;
  }
  if (!gotLine) { c.stop(); return; }

  // "GET /path?query HTTP/1.1"
  int sp1 = line.indexOf(' ');
  int sp2 = line.indexOf(' ', sp1 + 1);
  String target = line.substring(sp1 + 1, sp2 < 0 ? line.length() : sp2);
  int qm = target.indexOf('?');
  String path = qm < 0 ? target : target.substring(0, qm);
  String q = qm < 0 ? "" : target.substring(qm + 1);

  if (setupMode) {                        // only the setup page while in setup mode
    if (path == "/save") {
      String ssid = urlDecode(arg(q, "pick"));
      if (ssid.length() == 0) ssid = urlDecode(arg(q, "other"));
      ssid.trim();
      String pass = urlDecode(arg(q, "pass"));
      String key = urlDecode(arg(q, "key"));
      key.trim();
      if (key.length() == 0) key = apiKey;
      if (ssid.length() == 0 || ssid.length() > 32) {
        sendHtml(c, setupPage("Choose a network, or type its name."));
      } else if (pass.length() > 63 || (pass.length() > 0 && pass.length() < 8)) {
        sendHtml(c, setupPage("Wi-Fi passwords are 8 to 63 characters. Check it and try again."));
      } else if (!saveWifiDetails(ssid, pass, key)) {
        sendHtml(c, setupPage("Couldn't save to the GIGA's memory. Try again."));
      } else {
        sendHtml(c, donePage(ssid));
        delay(1500);
        c.stop();
        restart();
      }
    } else if (path == "/status") {        // lets the laptop app see it's waiting for Wi-Fi
      send(c, 200, String("{\"fw\":\"") + FW + "\",\"board\":\"giga\",\"setup\":true,\"networks\":[" + apJson + "]}");
    } else if (path == "/favicon.ico") {
      send(c, 404, "{}");
    } else {
      sendHtml(c, setupPage(""));
    }
  } else if (strlen(apiKey) > 0 && arg(q, "k") != apiKey) {
    send(c, 403, "{\"error\":\"wrong key\"}");
  } else if (path == "/wifi") {           // /wifi?forget=1: wipe the saved Wi-Fi and restart into setup mode
    if (arg(q, "forget") == "1") {
      bool ok = saveWifiDetails("", "", apiKey);
      send(c, 200, ok ? "{\"ok\":true,\"next\":\"setup mode\"}" : "{\"ok\":false}");
      delay(500);
      c.stop();
      if (ok) restart();
    } else {
      send(c, 200, "{\"wifi\":\"" + jsonEsc(netSsid) + "\"}");
    }
  } else if (path == "/status") {
    send(c, 200, statusJson());
  } else if (path == "/events") {
    send(c, 200, eventsJson(arg(q, "since").toInt()));
  } else if (path == "/config") {
    applyConfig(q);
    send(c, 200, statusJson());
  } else if (path == "/hold") {           // call every ~250 ms while the button is held
    int dir = arg(q, "dir") == "-1" ? -1 : 1;
    int speed = arg(q, "speed") != "" ? clampL(arg(q, "speed").toInt(), 60, 255) : cfg.speed;
    if (pumping && pumpSrc == 'H' && pumpDir == dir) {
      if (millis() - pumpStart < HOLD_MAX_MS) pumpUntil = millis() + HOLD_GRACE_MS;
    } else {
      startPump(dir, speed, HOLD_GRACE_MS, 'H');
    }
    send(c, 200, statusJson());
  } else if (path == "/run") {
    int dir = arg(q, "dir") == "-1" ? -1 : 1;
    long ms = clampL(arg(q, "ms").toInt(), 500, RUN_MAX_MS);
    startPump(dir, cfg.speed, ms, 'M');
    send(c, 200, statusJson());
  } else if (path == "/stop") {
    stopPump();
    send(c, 200, statusJson());
  } else if (path == "/reset") {
    tries = 0;
    state = soilAvg > cfg.dry ? DRY_WAIT : WET;
    drySince = millis();
    send(c, 200, statusJson());
  } else {
    send(c, 404, "{\"error\":\"try /status /events /config /hold /run /stop /reset /wifi\"}");
  }
  delay(1);
  c.stop();
}

// ----------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  motorOff();
  pinMode(LEDR, OUTPUT);
  digitalWrite(LEDR, HIGH);
  pinMode(LEDB, OUTPUT);
  digitalWrite(LEDB, HIGH);
  dht.begin();
  soilAvg = analogRead(SOIL);
  loadWifiDetails();
  if (netSsid[0]) connectWifi(); else startSetupMode();
  lastWifiCheck = millis();
}

void loop() {
  readSensors();
  pumpTick();
  controlTick();
  handleClient();
  wifiTick();
}
