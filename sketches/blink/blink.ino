// Beginner deck: blink an LED on pin 13 (through a 220 ohm resistor).
const int LED = 13;

void setup() {
  pinMode(LED, OUTPUT);
}

void loop() {
  digitalWrite(LED, HIGH);  // on
  delay(500);               // wait 0.5 s
  digitalWrite(LED, LOW);   // off
  delay(500);
}
