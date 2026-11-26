// Step 22: print the soil sensor reading twice a second.
// Open Tools > Serial Monitor at 115200 baud.
void setup() {
  Serial.begin(115200);
}

void loop() {
  Serial.println(analogRead(A0));
  delay(500);
}
