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
// Before uploading: create arduino_secrets.h next to this file
// (copy arduino_secrets.example.h) and put in your Wi-Fi name and password.
// Needs the "DHT sensor library" by Adafruit.

#include <WiFi.h>
#include <DHT.h>
#include "arduino_secrets.h"   // WIFI_SSID, WIFI_PASS, API_KEY

const char* FW = "giga-waterer/1.0";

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
unsigned long lastSoilRead = 0, lastDhtRead = 0, lastWifiCheck = 0, lastIpPrint = 0;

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
    if (!isnan(t)) temp = t;
    if (!isnan(h)) hum = h;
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
void connectWifi() {
  if (pumping && pumpSrc == 'H') stopPump();   // connecting blocks for a few seconds
  Serial.print("Connecting to Wi-Fi ");
  Serial.println(WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  if (WiFi.status() == WL_CONNECTED) {
    server.begin();
    Serial.print("Connected. Open the app and use this address: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("Wi-Fi failed; trying again in 10 s. Watering still works.");
  }
}

void wifiTick() {
  unsigned long now = millis();
  if (now - lastWifiCheck >= 10000) {
    lastWifiCheck = now;
    if (WiFi.status() != WL_CONNECTED) connectWifi();
  }
  if (now - lastIpPrint >= 30000) {
    lastIpPrint = now;
    Serial.print("IP ");
    Serial.print(WiFi.localIP());
    Serial.print("  soil ");
    Serial.print((int)soilAvg);
    Serial.print("  state ");
    Serial.println(STATE_NAMES[state]);
  }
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

void send(WiFiClient& c, int code, const String& body) {
  c.print("HTTP/1.1 ");
  c.print(code);
  c.print(code == 200 ? " OK" : (code == 403 ? " Forbidden" : " Not Found"));
  c.print("\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: ");
  c.print(body.length());
  c.print("\r\n\r\n");
  c.print(body);
}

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
    if (ch != '\r' && line.length() < 400) line += ch;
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

  if (strlen(API_KEY) > 0 && arg(q, "k") != API_KEY) {
    send(c, 403, "{\"error\":\"wrong key\"}");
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
    send(c, 404, "{\"error\":\"try /status /events /config /hold /run /stop /reset\"}");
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
  dht.begin();
  soilAvg = analogRead(SOIL);
  connectWifi();
  lastWifiCheck = millis();
}

void loop() {
  readSensors();
  pumpTick();
  controlTick();
  handleClient();
  wifiTick();
}
