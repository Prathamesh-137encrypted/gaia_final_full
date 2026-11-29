/*
  GAIA Rover - Arduino Nano controller

  Based on the tested sensor sketch (DHT11, MQ5/MQ6 behind P-MOSFETs, soil probe, HC-SR04),
  extended with a 2-motor L298N drive, an on-board obstacle stop and a drive failsafe.

  UART with the ESP32-CAM (SoftwareSerial 9600):
    Nano D10 = RX (from ESP32 GPIO14), Nano D11 = TX (to ESP32 GPIO13 via divider)

  Commands received from the ESP32 (one per line):
    MQ5=1 | MQ5=0 | MQ6=1 | MQ6=0   power the gas sensors (unchanged from the tested sketch)
    D<left>,<right>                 drive, each -255..255 (e.g. D180,-180)
    S                               stop
    OBS=<cm>                        obstacle stop distance (5..100, default 20; RAM only)

  Lines sent to the ESP32:
    full telemetry JSON, once per second (as before, plus "obstacle","drive_l","drive_r")
    {"t":"d","cm":18.2,"obs":1,"l":120,"r":120}   fast distance line every 250 ms while moving
                                                  (the ESP32 uses it locally and does NOT forward it)

  Safety (all on the Nano, independent of Wi-Fi):
    - forward motion is cut when the front distance is below OBSTACLE_STOP_CM; reverse / turn-in-place stay allowed
    - motors stop if no drive command arrived for DRIVE_FAILSAFE_MS
    - the drive starts from rest with a short ramp (no wheel slip / current spike); stopping is immediate

  L298N wiring (EDIT THE PINS BELOW TO MATCH YOUR WIRING):
    ENA -> D5 (PWM)  IN1 -> D4   IN2 -> D8     left motor on OUT1/OUT2
    ENB -> D9 (PWM)  IN3 -> D12  IN4 -> A5     right motor on OUT3/OUT4
    Remove the ENA/ENB jumpers on the L298N so PWM can control speed.
    Power the motors from their own battery, tie the grounds together (Nano GND = L298N GND = battery -).
*/

#include <DHT.h>
#include <SoftwareSerial.h>
#include <math.h>

// ==========================================
// PIN CONFIGURATION
// ==========================================

// DHT11
#define DHT_PIN 2
#define DHT_TYPE DHT11

// MQ sensors
#define MQ5_ANALOG A0
#define MQ6_ANALOG A1

// Soil moisture
#define SOIL_PIN A2

// Ultrasonic sensor
#define TRIG_PIN A3
#define ECHO_PIN A4

// MOSFET control pins
#define MQ5_GATE 6
#define MQ6_GATE 7

// L298N motor driver (ASSUMED wiring, change to match yours)
#define MOTOR_ENA 5    // left speed (PWM)
#define MOTOR_IN1 4
#define MOTOR_IN2 8
#define MOTOR_ENB 9    // right speed (PWM)
#define MOTOR_IN3 12
#define MOTOR_IN4 A5   // A5 used as a digital output

// Flip these if a motor turns the wrong way when told to go forward.
#define LEFT_INVERT false
#define RIGHT_INVERT false

// Software UART: RX, TX
// Nano D10 = RX, Nano D11 = TX
SoftwareSerial espLink(10, 11);

// ==========================================
// SENSOR OBJECTS
// ==========================================

DHT dht(DHT_PIN, DHT_TYPE);

// ==========================================
// DRIVE SETTINGS
// ==========================================

const int MAX_PWM = 230;                       // never exceed this duty (protects BO motors / battery)
const unsigned long DRIVE_FAILSAFE_MS = 700;   // stop if no drive command for this long
const unsigned long RAMP_INTERVAL_MS = 20;
const int RAMP_STEP = 30;                      // PWM units per ramp step when speeding up

int obstacleStopCm = 20;                       // forward motion is blocked below this (OBS=<cm> changes it)
const int OBSTACLE_CLEAR_MARGIN_CM = 5;        // hysteresis: clears at stop + margin

const unsigned long DISTANCE_INTERVAL_IDLE_MS = 1000;
const unsigned long DISTANCE_INTERVAL_MOVING_MS = 100;
const unsigned long FAST_REPORT_INTERVAL_MS = 250;

// ==========================================
// SENSOR STATES
// ==========================================

bool mq5Enabled = false;
bool mq6Enabled = false;

float temperatureC = NAN;
float humidity = NAN;
float lastDistanceCm = NAN;

bool obstacleActive = false;

int targetL = 0, targetR = 0;   // requested motor speeds
int curL = 0, curR = 0;         // speeds currently applied
unsigned long lastDriveCmd = 0;
unsigned long lastRamp = 0;

unsigned long lastDHTRead = 0;
unsigned long lastSend = 0;
unsigned long lastDistanceRead = 0;
unsigned long lastFastReport = 0;

const unsigned long DHT_INTERVAL = 2000;
const unsigned long SEND_INTERVAL = 1000;

unsigned long sequenceNumber = 0;

// ==========================================
// MOSFET CONTROL
// P-MOSFET: LOW = ON, HIGH = OFF
// ==========================================

void setMQ5(bool enabled) {
  mq5Enabled = enabled;
  digitalWrite(MQ5_GATE, enabled ? LOW : HIGH);
  Serial.print("MQ5: ");
  Serial.println(enabled ? "ON" : "OFF");
}

void setMQ6(bool enabled) {
  mq6Enabled = enabled;
  digitalWrite(MQ6_GATE, enabled ? LOW : HIGH);
  Serial.print("MQ6: ");
  Serial.println(enabled ? "ON" : "OFF");
}

// ==========================================
// MOTORS
// ==========================================

void setMotor(uint8_t enPin, uint8_t inA, uint8_t inB, int speed, bool invert) {
  if (invert) speed = -speed;
  speed = constrain(speed, -255, 255);

  if (speed > 0) {
    digitalWrite(inA, HIGH);
    digitalWrite(inB, LOW);
    analogWrite(enPin, speed);
  } else if (speed < 0) {
    digitalWrite(inA, LOW);
    digitalWrite(inB, HIGH);
    analogWrite(enPin, -speed);
  } else {
    digitalWrite(inA, LOW);
    digitalWrite(inB, LOW);
    analogWrite(enPin, 0);
  }
}

void applyMotors() {
  setMotor(MOTOR_ENA, MOTOR_IN1, MOTOR_IN2, curL, LEFT_INVERT);
  setMotor(MOTOR_ENB, MOTOR_IN3, MOTOR_IN4, curR, RIGHT_INVERT);
}

void stopDrive() {
  targetL = 0;
  targetR = 0;
  curL = 0;
  curR = 0;
  applyMotors();
}

bool isMoving() {
  return targetL != 0 || targetR != 0 || curL != 0 || curR != 0;
}

// Forward motion = both wheels pushing the rover ahead overall. Reverse and turning in place are allowed.
void enforceObstacle() {
  if (obstacleActive && (targetL + targetR) > 0) {
    stopDrive();
  }
}

void setDriveTarget(int left, int right) {
  targetL = constrain(left, -MAX_PWM, MAX_PWM);
  targetR = constrain(right, -MAX_PWM, MAX_PWM);
  lastDriveCmd = millis();

  enforceObstacle();

  if (targetL == 0 && targetR == 0) {
    stopDrive();
  }
}

int rampToward(int current, int target) {
  if (target == 0) return 0;                         // stop immediately
  if ((current > 0 && target < 0) || (current < 0 && target > 0)) return 0;  // brake before reversing
  if (abs(target) <= abs(current)) return target;    // slowing down: follow at once
  int step = target > current ? RAMP_STEP : -RAMP_STEP;
  int next = current + step;
  if ((step > 0 && next > target) || (step < 0 && next < target)) next = target;
  return next;
}

void updateMotors(unsigned long now) {
  // Failsafe: no recent command -> stop
  if ((targetL != 0 || targetR != 0) && (now - lastDriveCmd > DRIVE_FAILSAFE_MS)) {
    stopDrive();
    Serial.println(F("Drive failsafe: stopped"));
    return;
  }

  if (now - lastRamp < RAMP_INTERVAL_MS) return;
  lastRamp = now;

  int nextL = rampToward(curL, targetL);
  int nextR = rampToward(curR, targetR);
  if (nextL != curL || nextR != curR) {
    curL = nextL;
    curR = nextR;
    applyMotors();
  }
}

// ==========================================
// RECEIVE COMMANDS FROM ESP32
// ==========================================

void processCommand(char *cmd) {

  if (strcmp(cmd, "MQ5=1") == 0) {
    setMQ5(true);
  }
  else if (strcmp(cmd, "MQ5=0") == 0) {
    setMQ5(false);
  }
  else if (strcmp(cmd, "MQ6=1") == 0) {
    setMQ6(true);
  }
  else if (strcmp(cmd, "MQ6=0") == 0) {
    setMQ6(false);
  }
  else if (cmd[0] == 'D') {
    int left = 0, right = 0;
    if (sscanf(cmd + 1, "%d,%d", &left, &right) == 2) {
      setDriveTarget(left, right);
    }
  }
  else if (strcmp(cmd, "S") == 0) {
    stopDrive();
  }
  else if (strncmp(cmd, "OBS=", 4) == 0) {
    int cm = atoi(cmd + 4);
    obstacleStopCm = constrain(cm, 5, 100);
    Serial.print(F("Obstacle stop distance: "));
    Serial.println(obstacleStopCm);
  }

}

void receiveCommands() {

  static char commandBuffer[32];
  static byte index = 0;

  while (espLink.available()) {

    char c = espLink.read();

    if (c == '\n') {

      commandBuffer[index] = '\0';

      if (index > 0) processCommand(commandBuffer);

      index = 0;

    }
    else if (c != '\r') {

      if (index < sizeof(commandBuffer) - 1) {
        commandBuffer[index++] = c;
      }
      else {
        index = 0;
      }

    }

  }

}

// ==========================================
// ULTRASONIC DISTANCE
// ==========================================

float getDistanceCM() {

  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);

  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);

  digitalWrite(TRIG_PIN, LOW);

  unsigned long duration =
    pulseIn(ECHO_PIN, HIGH, 25000UL);

  if (duration == 0) {
    return NAN;
  }

  return duration * 0.0343 / 2.0;

}

// Measure, update the obstacle flag (with hysteresis) and cut forward motion if needed.
void updateDistance() {
  lastDistanceCm = getDistanceCM();

  // NaN = no echo (nothing within ~4 m, or a sensor fault): treated as clear.
  bool valid = !isnan(lastDistanceCm) && lastDistanceCm >= 2.0;

  if (valid && lastDistanceCm < obstacleStopCm) {
    obstacleActive = true;
  } else if (!valid || lastDistanceCm > obstacleStopCm + OBSTACLE_CLEAR_MARGIN_CM) {
    obstacleActive = false;
  }

  enforceObstacle();
}

// ==========================================
// PRINT FLOAT OR JSON NULL
// ==========================================

void printFloatOrNull(Stream &out, float value) {

  if (isnan(value)) {
    out.print(F("null"));
  }
  else {
    out.print(value, 1);
  }

}

// ==========================================
// GENERATE JSON TELEMETRY
// ==========================================

void sendTelemetry(
  Stream &out,
  unsigned long seq,
  unsigned long uptime,
  int mq5Raw,
  int mq6Raw,
  int soilRaw,
  float distance
) {

  out.print(F("{\"seq\":"));
  out.print(seq);

  out.print(F(",\"uptime_ms\":"));
  out.print(uptime);

  out.print(F(",\"temp_c\":"));
  printFloatOrNull(out, temperatureC);

  out.print(F(",\"humidity_pct\":"));
  printFloatOrNull(out, humidity);

  out.print(F(",\"mq5_enabled\":"));
  out.print(mq5Enabled ? F("true") : F("false"));

  out.print(F(",\"mq5_raw\":"));

  if (mq5Enabled) {
    out.print(mq5Raw);
  }
  else {
    out.print(F("null"));
  }

  out.print(F(",\"mq6_enabled\":"));
  out.print(mq6Enabled ? F("true") : F("false"));

  out.print(F(",\"mq6_raw\":"));

  if (mq6Enabled) {
    out.print(mq6Raw);
  }
  else {
    out.print(F("null"));
  }

  out.print(F(",\"soil_raw\":"));
  out.print(soilRaw);

  out.print(F(",\"distance_cm\":"));
  printFloatOrNull(out, distance);

  out.print(F(",\"obstacle\":"));
  out.print(obstacleActive ? 1 : 0);

  out.print(F(",\"drive_l\":"));
  out.print(curL);

  out.print(F(",\"drive_r\":"));
  out.print(curR);

  out.println(F("}"));

}

// Short line used while driving so the app sees the distance quickly. The ESP32 does not forward it.
void sendFastDistance() {
  espLink.print(F("{\"t\":\"d\",\"cm\":"));
  printFloatOrNull(espLink, lastDistanceCm);
  espLink.print(F(",\"obs\":"));
  espLink.print(obstacleActive ? 1 : 0);
  espLink.print(F(",\"l\":"));
  espLink.print(curL);
  espLink.print(F(",\"r\":"));
  espLink.print(curR);
  espLink.println(F("}"));
}

// ==========================================
// SETUP
// ==========================================

void setup() {

  Serial.begin(115200);

  // UART connection with ESP32
  espLink.begin(9600);

  // DHT initialization
  dht.begin();

  // Configure MOSFET pins.
  // Set output latch HIGH before setting OUTPUT,
  // so P-MOSFET sensors default to OFF.
  digitalWrite(MQ5_GATE, HIGH);
  digitalWrite(MQ6_GATE, HIGH);

  pinMode(MQ5_GATE, OUTPUT);
  pinMode(MQ6_GATE, OUTPUT);

  // Motor driver: outputs low first so the motors stay still at boot
  digitalWrite(MOTOR_IN1, LOW);
  digitalWrite(MOTOR_IN2, LOW);
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);
  pinMode(MOTOR_ENA, OUTPUT);
  pinMode(MOTOR_ENB, OUTPUT);
  pinMode(MOTOR_IN1, OUTPUT);
  pinMode(MOTOR_IN2, OUTPUT);
  pinMode(MOTOR_IN3, OUTPUT);
  pinMode(MOTOR_IN4, OUTPUT);
  stopDrive();

  // Analog inputs
  pinMode(MQ5_ANALOG, INPUT);
  pinMode(MQ6_ANALOG, INPUT);
  pinMode(SOIL_PIN, INPUT);

  // Ultrasonic
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);

  digitalWrite(TRIG_PIN, LOW);

  Serial.println(F("Rover Nano Controller Started"));
  Serial.println(F("MQ5 and MQ6 are OFF initially, motors stopped"));

}

// ==========================================
// MAIN LOOP
// ==========================================

void loop() {

  unsigned long now = millis();

  // 1. Receive commands from ESP32 (drive, stop, MQ power, obstacle distance)
  receiveCommands();

  // 2. Motors: failsafe + soft start
  updateMotors(now);

  // 3. Read DHT11 every 2 seconds
  if (now - lastDHTRead >= DHT_INTERVAL) {

    lastDHTRead = now;

    humidity = dht.readHumidity();
    temperatureC = dht.readTemperature();

  }

  // 4. Distance: every 100 ms while moving (for the obstacle stop), every 1 s when idle
  unsigned long distanceInterval = isMoving() ? DISTANCE_INTERVAL_MOVING_MS : DISTANCE_INTERVAL_IDLE_MS;
  if (now - lastDistanceRead >= distanceInterval) {
    lastDistanceRead = now;
    updateDistance();
  }

  // 5. Fast distance line while moving
  if (isMoving() && now - lastFastReport >= FAST_REPORT_INTERVAL_MS) {
    lastFastReport = now;
    sendFastDistance();
  }

  // 6. Send telemetry every second
  if (now - lastSend >= SEND_INTERVAL) {

    lastSend = now;

    int mq5Raw = mq5Enabled
      ? analogRead(MQ5_ANALOG) : -1;

    int mq6Raw = mq6Enabled
      ? analogRead(MQ6_ANALOG) : -1;

    int soilRaw = analogRead(SOIL_PIN);

    sequenceNumber++;

    // Send to ESP32
    sendTelemetry(
      espLink,
      sequenceNumber,
      now,
      mq5Raw,
      mq6Raw,
      soilRaw,
      lastDistanceCm
    );

    // Also display on Nano Serial Monitor
    sendTelemetry(
      Serial,
      sequenceNumber,
      now,
      mq5Raw,
      mq6Raw,
      soilRaw,
      lastDistanceCm
    );

  }

}
