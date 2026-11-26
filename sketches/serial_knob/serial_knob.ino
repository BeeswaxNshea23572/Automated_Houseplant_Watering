// Beginner deck, project 3: print the knob reading to the Serial Monitor.
void setup() {
  Serial.begin(115200);
}

void loop() {
  int knob = analogRead(A0);
  Serial.println(knob);
  delay(200);  // 5 readings a second
}
