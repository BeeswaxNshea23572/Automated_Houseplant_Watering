// Step 18: run the pump for 1 minute, rest for 10 s, repeat.
// Catch one full run in a measuring cup: that is your mL per minute (label: up to 100).
// L298N IN1 -> D9, IN2 -> D8, ENA jumper cap on.
const int IN1 = 9;
const int IN2 = 8;

void setup() {
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  digitalWrite(IN2, LOW);
}

void loop() {
  analogWrite(IN1, 255);   // pump on, full speed
  delay(60000);            // for 1 minute
  analogWrite(IN1, 0);     // pump off
  delay(10000);            // wait 10 s
}
