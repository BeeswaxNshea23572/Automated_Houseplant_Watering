// Test both sensors: soil moisture and DHT22 (temperature + humidity).
// Open Tools > Serial Monitor at 115200 baud.
// Needs the "DHT sensor library" by Adafruit (Tools > Manage Libraries).
// Safe to run on USB only: it never touches the pump.

#include <DHT.h>                  // library that decodes the DHT22

const int SOIL    = A0;           // soil sensor AOUT
const int DHT_PIN = 2;            // DHT22 "out" pin

DHT dht(DHT_PIN, DHT22);          // a DHT22 (AM2302) sensor called dht, on pin 2

void setup() {
  Serial.begin(115200);           // open the text link to the laptop
  dht.begin();                    // wake the DHT22 up
}

void loop() {
  int soil = analogRead(SOIL);           // 0-1023: higher = drier
  float temp = dht.readTemperature();    // degrees C
  float hum = dht.readHumidity();        // percent

  Serial.print("Soil: ");
  Serial.print(soil);
  Serial.print("   Temp: ");
  Serial.print(temp);
  Serial.print(" C   Humidity: ");
  Serial.print(hum);
  Serial.println(" %");

  delay(2000);                    // DHT22 can only read every 2 seconds
}
