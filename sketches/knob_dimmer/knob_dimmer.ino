// Beginner deck, project 2: potentiometer on A0 dims the LED on pin 13.
void setup() {
  pinMode(13, OUTPUT);
}

void loop() {
  int knob = analogRead(A0);  // 0-1023
  int level = map(knob, 0, 1023, 0, 255);
  analogWrite(13, level);     // brightness
}
