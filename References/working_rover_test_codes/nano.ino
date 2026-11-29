Nano code 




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

// Software UART: RX, TX
// Nano D10 = RX, Nano D11 = TX
SoftwareSerial espLink(10, 11);

// ==========================================
// SENSOR OBJECTS
// ==========================================

DHT dht(DHT_PIN, DHT_TYPE);

// ==========================================
// SENSOR STATES
// ==========================================

bool mq5Enabled = false;
bool mq6Enabled = false;

float temperatureC = NAN;
float humidity = NAN;

unsigned long lastDHTRead = 0;
unsigned long lastSend = 0;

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
// RECEIVE COMMANDS FROM ESP32
// Commands: MQ5=1, MQ5=0, MQ6=1, MQ6=0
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

}

void receiveCommands() {

  static char commandBuffer[20];
  static byte index = 0;

  while (espLink.available()) {

    char c = espLink.read();

    if (c == '\n') {

      commandBuffer[index] = '\0';

      processCommand(commandBuffer);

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

  out.println(F("}"));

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

  // Analog inputs
  pinMode(MQ5_ANALOG, INPUT);
  pinMode(MQ6_ANALOG, INPUT);
  pinMode(SOIL_PIN, INPUT);

  // Ultrasonic
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);

  digitalWrite(TRIG_PIN, LOW);

  Serial.println(F("Rover Nano Controller Started"));
  Serial.println(F("MQ5 and MQ6 are OFF initially"));

}

// ==========================================
// MAIN LOOP
// ==========================================

void loop() {

  unsigned long now = millis();

  // 1. Receive commands from ESP32
  receiveCommands();

  // 2. Read DHT11 every 2 seconds
  if (now - lastDHTRead >= DHT_INTERVAL) {

    lastDHTRead = now;

    humidity = dht.readHumidity();
    temperatureC = dht.readTemperature();

  }

  // 3. Send telemetry every second
  if (now - lastSend >= SEND_INTERVAL) {

    lastSend = now;

    int mq5Raw = mq5Enabled
      ? analogRead(MQ5_ANALOG) : -1;

    int mq6Raw = mq6Enabled
      ? analogRead(MQ6_ANALOG) : -1;

    int soilRaw = analogRead(SOIL_PIN);

    float distance = getDistanceCM();

    sequenceNumber++;

    // Send to ESP32
    sendTelemetry(
      espLink,
      sequenceNumber,
      now,
      mq5Raw,
      mq6Raw,
      soilRaw,
      distance
    );

    // Also display on Nano Serial Monitor
    sendTelemetry(
      Serial,
      sequenceNumber,
      now,
      mq5Raw,
      mq6Raw,
      soilRaw,
      distance
    );

  }

}








 	

