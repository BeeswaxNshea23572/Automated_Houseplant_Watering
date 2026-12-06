// Automatic plant watering for the Arduino GIGA R1
// Parts: capacitive soil sensor v2.0, DHT22, L298N driver, 12 V peristaltic pump
// Matches Steps 26-28 of the "GIGA Plant Watering Build" deck.
//
// Wiring
//   Soil sensor  VCC -> 3.3 V rail, GND -> GND rail, AOUT -> A0
//   DHT22        +   -> 3.3 V rail, -   -> GND rail, out  -> D2
//   L298N        IN1 -> D9 (PWM), IN2 -> D8, ENA jumper cap ON
//                12V <- adapter +, GND <- adapter - AND GIGA GND, 5V empty
//   Pump         OUT1 / OUT2
//
// Needs the "DHT sensor library" by Adafruit (Tools > Manage Libraries).

#include <DHT.h>

// ---- Pins ----
const int SOIL    = A0;  // soil sensor
const int IN1     = 9;   // pump speed (PWM)
const int IN2     = 8;   // pump direction
const int DHT_PIN = 2;   // DHT22 data

// ---- Settings: change these to suit your plant ----
const int   DRY        = 640;    // readings above this = dry
                                 // this build: air 855, water 317 -> 317 + 0.6 * (855 - 317) = 640
                                 // check against real dry soil and adjust
const int   PUMP_SPEED = 255;    // 0-255, full speed
const long  PUMP_MS    = 30000;  // 30 s, roughly 40 mL with this pump (max 100 mL/min)
                                 // exact: mL wanted / your mL per minute (Step 24) * 60000
const long  SOAK_MS    = 60000;  // wait for the water to soak in
const long  CHECK_MS   = 60000;  // time between checks
const float MAX_TEMP   = 35.0;   // skip watering above this (deg C)
const int   MAX_TRIES  = 5;      // waterings in a row before giving up

DHT dht(DHT_PIN, DHT22);
int tries = 0;                   // waterings in a row

void setup() {
  Serial.begin(115200);
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  pumpOff();
  pinMode(LEDR, OUTPUT);
  digitalWrite(LEDR, HIGH);      // red LED off (it is active-low)
  dht.begin();
}

void pumpOn() {
  digitalWrite(IN2, LOW);
  analogWrite(IN1, PUMP_SPEED);
}

void pumpOff() {
  analogWrite(IN1, 0);
  digitalWrite(IN2, LOW);
}

void waterOnce() {
  pumpOn();
  delay(PUMP_MS);
  pumpOff();
}

void loop() {
  int soil = analogRead(SOIL);
  float temp = dht.readTemperature();
  Serial.print(soil); Serial.print("  "); Serial.println(temp);
  bool dry = soil > DRY;
  bool tooHot = !isnan(temp) && temp > MAX_TEMP;
  if (dry && !tooHot && tries < MAX_TRIES) {
    waterOnce();
    tries = tries + 1;
    delay(SOAK_MS);
  } else if (dry && tries == MAX_TRIES) {
    digitalWrite(LEDR, LOW);     // red = check me (tank empty? tube out?)
  } else if (!dry) {
    tries = 0;
    digitalWrite(LEDR, HIGH);    // all good
  }
  delay(CHECK_MS);
}
