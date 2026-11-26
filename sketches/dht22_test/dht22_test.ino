// Step 19: print temperature and humidity every 2 s.
// Needs "DHT sensor library" by Adafruit. DHT22 out -> D2.
#include <DHT.h>

DHT dht(2, DHT22);

void setup() {
  Serial.begin(115200);
  dht.begin();
}

void loop() {
  Serial.print(dht.readTemperature());
  Serial.print(" C   ");
  Serial.print(dht.readHumidity());
  Serial.println(" %");
  delay(2000);
}
