// Beginner deck, project 1: button on pin 2 (to GND) lights the LED on pin 13.
void setup() {
  pinMode(2, INPUT_PULLUP);
  pinMode(13, OUTPUT);
}

void loop() {
  if (digitalRead(2) == LOW) {
    digitalWrite(13, HIGH);  // pressed
  } else {
    digitalWrite(13, LOW);   // released
  }
}
