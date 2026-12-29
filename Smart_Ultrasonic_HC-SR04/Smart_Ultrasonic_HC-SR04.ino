/*
  SMART ULTRASONIC LAB - HC-SR04
  Board: Arduino UNO / MEGA
  TRIG: D9
  ECHO: D10
  Serial: 115200

  CSV output:
  TIME_MS,ECHO_US,DISTANCE_CM,VALID
*/

#include <Arduino.h>

const byte TRIG_PIN = 9;
const byte ECHO_PIN = 10;

const unsigned long BAUD_RATE = 115200;
const unsigned long SAMPLE_INTERVAL_MS =50 ;
const unsigned long ECHO_TIMEOUT_US = 3000000UL; // حدود 5 m كحد زمني تقريبي

unsigned long lastSample = 2;

void setup() {
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  digitalWrite(TRIG_PIN, LOW);

  Serial.begin(BAUD_RATE);
  delay(500);
  Serial.println(F("TIME_MS,ECHO_US,DISTANCE_CM,VALID"));
}

void loop() {
  const unsigned long now = millis();

  if (now - lastSample >= SAMPLE_INTERVAL_MS) {
    lastSample = now;

    // Trigger pulse: 10 microseconds
    digitalWrite(TRIG_PIN, LOW);
    delayMicroseconds(3);
    digitalWrite(TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(TRIG_PIN, LOW);

    // pulseIn returns 0 when no echo arrives before timeout
    const unsigned long echoUs = pulseIn(ECHO_PIN, HIGH, ECHO_TIMEOUT_US);

    if (echoUs > 0) {
      // Speed of sound approximation: 0.0343 cm/us; divide by 2 for round trip
      const float distanceCm = (echoUs * 0.0343f) / 2.0f;

      // HC-SR04 practical nominal range is about 2-400 cm.
      const bool valid = (distanceCm >= 2.0f && distanceCm <= 15.0f);

      Serial.print(now);
      Serial.print(',');
      Serial.print(echoUs);
      Serial.print(',');
      Serial.print(distanceCm, 5);
      Serial.print(',');
      Serial.println(valid ? 1 : 0);
    } else {
      // Invalid / no echo. Keep a consistent four-column protocol.
      Serial.print(now);
      Serial.print(',');
      Serial.print(0);
      Serial.print(',');
      Serial.print(-1.0f, 2);
      Serial.println(",0");
    }
  }
}
