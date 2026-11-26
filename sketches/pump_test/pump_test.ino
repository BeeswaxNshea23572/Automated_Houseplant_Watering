// Step 18: run the pump for 5 s, rest for 10 s, repeat.
// L298N IN1 -> D9, IN2 -> D8, ENA jumper cap on.
const int IN1 = 9;
const int IN2 = 8;

void setup() {
  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  digitalWrite(IN2, LOW);
}

void loop() {
  analogWrite(IN1, 200);   // pump on
  delay(5000);             // for 5 s
  analogWrite(IN1, 0);     // pump off
  delay(10000);            // wait 10 s
}
