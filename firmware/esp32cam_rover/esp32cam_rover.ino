/*
  GAIA Rover - AI-Thinker ESP32-CAM + SINGLE Arduino Nano

  Based on the user's previously working GAIA ESP32-CAM template.

  Features:
    - Wi-Fi Station Mode (joins existing hotspot/router)
    - Local MJPEG stream: http://ESP32_IP:81/stream
    - Local JSON telemetry: http://ESP32_IP/data
    - Local high-resolution snapshot: http://ESP32_IP/capture
    - Forwards Nano JSON telemetry to the GAIA backend: POST /api/telemetry (X-Device-Key header)
    - Drive control server on port 82 (own task): POST /api/drive, /api/stop, /api/config, GET /api/state (X-Control-Key)
    - Applies backend-controlled MQ5/MQ6 power switches (response of the telemetry POST) via the Nano UART commands
    - Captures RGB565, converts to JPEG in software, uploads low-res preview: POST /api/camera/low
    - Polls laptop for high-resolution capture requests: GET /api/camera/command
    - Converts and uploads requested high-res JPEG: POST /api/camera/high?request_id=N

  Board: AI Thinker ESP32-CAM
  Arduino-ESP32 core: 3.x recommended
  PSRAM: Enabled

  UART wiring:
    ESP GPIO13 RX <- Nano D11 TX through 1k/2k divider
    ESP GPIO14 TX -> Nano D10 RX (3.3V is normally accepted by ATmega328P;
                                  use a level shifter if desired)
    Common GND

  GPIO13/GPIO14 overlap with microSD. Do not use microSD with this UART setup.

  The Nano must send one JSON object per line, ending in '\n'.
*/

#include <Arduino.h>
#include "esp_camera.h"
#include "img_converters.h"  // Software RGB565-to-JPEG conversion
#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include "esp_http_server.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

// =====================================================
// 1. WIFI CONFIGURATION
// =====================================================

const char* WIFI_SSID = "YOUR_HOTSPOT_NAME";
const char* WIFI_PASSWORD = "YOUR_HOTSPOT_PASSWORD";

// Use your laptop's Wi-Fi IPv4 address from ipconfig.
// Do NOT use 127.0.0.1 or localhost here.
const char* BACKEND_BASE_URL = "http://10.206.66.137:8000";

// Rover key issued by the GAIA admin panel (Admin -> Register rover). Sent as X-Device-Key.
const char* DEVICE_KEY = "REPLACE_WITH_DEVICE_KEY";
const char* DEVICE_HEADER = "X-Device-Key";

// Key the phone must send (X-Control-Key) to drive the rover. Shown in the app after registering the rover
// (Admin -> Register rover -> control key). Anyone on the Wi-Fi without it cannot move the rover.
const char* CONTROL_KEY = "REPLACE_WITH_CONTROL_KEY";
static const int MAX_DRIVE_PWM = 230;                       // same cap as the Nano
const unsigned long DRIVE_FAILSAFE_MS = 500;                // stop if the phone goes quiet

// These paths must match the Flask backend routes.
const char* TELEMETRY_PATH = "/api/telemetry";
const char* LOW_IMAGE_PATH = "/api/camera/low";
const char* HIGH_IMAGE_PATH = "/api/camera/high";
const char* COMMAND_PATH = "/api/camera/command";

// =====================================================
// 2. AI-THINKER ESP32-CAM CAMERA PINS
// =====================================================

#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

// =====================================================
// 3. NANO UART - PRESERVES THE WORKING TEMPLATE PINS
// =====================================================

static const int UART_RX_PIN = 13;  // ESP receives Nano D11 TX
static const int UART_TX_PIN = 14;  // ESP sends to Nano D10 RX
static const uint32_t UART_BAUD = 9600;

HardwareSerial NanoSerial(1);
WebServer webServer(80);
httpd_handle_t streamServer = nullptr;
SemaphoreHandle_t cameraMutex = nullptr;
SemaphoreHandle_t uartMutex = nullptr;   // serialises writes to the Nano from several tasks
httpd_handle_t controlServer = nullptr;

// =====================================================
// 4. CAMERA / TELEMETRY STATE
// =====================================================

// This camera reports that hardware JPEG is unsupported. Capture RGB565,
// then convert each frame to JPEG in software before streaming/uploading.
// IMPORTANT: Keep the camera sensor at one resolution after init.
// The driver allocates DMA/frame buffers during esp_camera_init(); changing
// framesize at runtime can cause cam_hal FB-SIZE mismatches.
static const framesize_t CAMERA_FRAME_SIZE = FRAMESIZE_QVGA; // fixed 320x240 RGB565
static const int LOW_JPEG_QUALITY = 28;    // software JPEG quality: lower = smaller/lower quality
static const int HIGH_JPEG_QUALITY = 88;   // software JPEG quality: higher = better quality

// Desired MQ switch state from the backend (-1 = not received yet).
// Soil on/off is handled in the backend ("probe in soil" flag); the Nano only powers MQ5/MQ6.
int desiredMq5 = -1;
int desiredMq6 = -1;
unsigned long lastSwitchCommandMs = 0;
const unsigned long SWITCH_COMMAND_MIN_INTERVAL_MS = 2000;

bool cameraReady = false;
bool telemetryValid = false;
String latestTelemetryJson = "{\"status\":\"waiting_for_nano\"}";

char telemetryLine[512];
size_t telemetryLineLength = 0;
unsigned long lastTelemetryMs = 0;

unsigned long lastLowUploadMs = 0;
unsigned long lastCommandPollMs = 0;
unsigned long lastReconnectMs = 0;
int lastCompletedCaptureId = 0;

const unsigned long LOW_UPLOAD_INTERVAL_MS = 1200;
const unsigned long COMMAND_POLL_INTERVAL_MS = 1000;
const unsigned long WIFI_RECONNECT_INTERVAL_MS = 10000;

// =====================================================
// 5. LOCAL ESP32 DIAGNOSTIC PAGE
// =====================================================

const char INDEX_HTML[] PROGMEM = R"HTML(
<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GAIA Rover ESP32</title>
<style>
body{font-family:Arial,sans-serif;margin:16px;background:#f4f6f8;color:#17202a}
.card{background:white;padding:14px;margin:10px 0;border-radius:12px;box-shadow:0 1px 5px #0001}
img{width:100%;max-width:640px;background:#111;border-radius:8px}
button{padding:11px 14px;margin:4px;border:0;border-radius:8px;background:#145da0;color:white;font-size:15px}
pre{white-space:pre-wrap;overflow-wrap:anywhere}
.small{color:#59636e;font-size:13px}
</style>
</head>
<body>
<h2>GAIA Rover - ESP32 diagnostics</h2>
<div class="small">Local ESP32 page. Backend uploads are handled separately.</div>
<div class="card">
<h3>Local low-resolution MJPEG stream</h3>
<img id="video" alt="Camera stream">
<p><a href="/capture" target="_blank">Open high-resolution snapshot</a></p>
</div>
<div class="card">
<h3>Nano sensor telemetry</h3>
<pre id="readings">Waiting for Nano telemetry...</pre>
</div>
<div class="card">
<h3>Network</h3>
<pre id="network">Loading...</pre>
</div>
<script>
const host=location.hostname;
document.getElementById('video').src='http://'+host+':81/stream';
async function refresh(){
  try{
    const r=await fetch('/data?t='+Date.now());
    const d=await r.json();
    document.getElementById('readings').textContent=JSON.stringify(d,null,2);
  }catch(e){
    document.getElementById('readings').textContent='Unable to read telemetry: '+e;
  }
  document.getElementById('network').textContent='ESP32 IP: '+location.hostname;
}
refresh();setInterval(refresh,1000);
</script>
</body>
</html>
)HTML";

// =====================================================
// SOFTWARE PREVIEW DOWNSAMPLING
// Camera remains fixed at QVGA. For preview only, select every second
// pixel/row to create a QQVGA RGB565 image before JPEG encoding.
// This avoids changing the sensor framesize after camera initialization.
// =====================================================

bool makePreviewJpeg(camera_fb_t* frame, uint8_t** jpgBuffer, size_t* jpgLength) {
  if (!frame || !jpgBuffer || !jpgLength) return false;

  *jpgBuffer = nullptr;
  *jpgLength = 0;

  if (frame->format != PIXFORMAT_RGB565 || frame->width < 2 || frame->height < 2) {
    return frame2jpg(frame, LOW_JPEG_QUALITY, jpgBuffer, jpgLength);
  }

  const uint16_t outWidth = frame->width / 2;
  const uint16_t outHeight = frame->height / 2;
  const size_t outLength = (size_t)outWidth * outHeight * 2;
  uint8_t* reduced = (uint8_t*)malloc(outLength);
  if (!reduced) {
    Serial.println("Preview downsample allocation failed");
    return false;
  }

  const size_t sourceRowBytes = (size_t)frame->width * 2;
  for (uint16_t y = 0; y < outHeight; ++y) {
    const uint8_t* sourceRow = frame->buf + ((size_t)y * 2 * sourceRowBytes);
    uint8_t* targetRow = reduced + ((size_t)y * outWidth * 2);
    for (uint16_t x = 0; x < outWidth; ++x) {
      const size_t sourceOffset = (size_t)x * 4; // every second RGB565 pixel
      const size_t targetOffset = (size_t)x * 2;
      targetRow[targetOffset] = sourceRow[sourceOffset];
      targetRow[targetOffset + 1] = sourceRow[sourceOffset + 1];
    }
  }

  bool converted = fmt2jpg(
    reduced,
    outLength,
    outWidth,
    outHeight,
    PIXFORMAT_RGB565,
    LOW_JPEG_QUALITY,
    jpgBuffer,
    jpgLength
  );

  free(reduced);
  return converted;
}

// =====================================================
// 6. MJPEG STREAM SERVER (PORT 81)
// =====================================================

static const char* STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=frame";
static const char* STREAM_BOUNDARY = "\r\n--frame\r\n";
static const char* STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static esp_err_t streamHandler(httpd_req_t* request) {
  esp_err_t result = httpd_resp_set_type(request, STREAM_CONTENT_TYPE);
  if (result != ESP_OK) return result;

  httpd_resp_set_hdr(request, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(request, "Cache-Control", "no-store");

  while (true) {
    if (xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(3000)) != pdTRUE) {
      return ESP_FAIL;
    }

    camera_fb_t* frame = esp_camera_fb_get();
    if (!frame) {
      xSemaphoreGive(cameraMutex);
      return ESP_FAIL;
    }

    uint8_t* jpgBuffer = nullptr;
    size_t jpgLength = 0;
    bool converted = makePreviewJpeg(frame, &jpgBuffer, &jpgLength);
    esp_camera_fb_return(frame);
    xSemaphoreGive(cameraMutex);

    if (!converted || jpgBuffer == nullptr || jpgLength == 0) {
      if (jpgBuffer) free(jpgBuffer);
      return ESP_FAIL;
    }

    char partHeader[80];
    int headerLength = snprintf(
      partHeader,
      sizeof(partHeader),
      STREAM_PART,
      (unsigned int)jpgLength
    );

    bool ok =
      (httpd_resp_send_chunk(request, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY)) == ESP_OK) &&
      (httpd_resp_send_chunk(request, partHeader, headerLength) == ESP_OK) &&
      (httpd_resp_send_chunk(request, (const char*)jpgBuffer, jpgLength) == ESP_OK);

    free(jpgBuffer);

    if (!ok) return ESP_FAIL;
    vTaskDelay(pdMS_TO_TICKS(120));
  }

  return ESP_OK;
}

void startStreamServer() {
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = 81;
  config.ctrl_port = 32769;
  config.max_uri_handlers = 4;

  if (httpd_start(&streamServer, &config) == ESP_OK) {
    httpd_uri_t streamUri = {};
    streamUri.uri = "/stream";
    streamUri.method = HTTP_GET;
    streamUri.handler = streamHandler;
    streamUri.user_ctx = nullptr;
    httpd_register_uri_handler(streamServer, &streamUri);
    Serial.println("Local MJPEG server started on port 81");
  } else {
    Serial.println("Failed to start MJPEG stream server");
  }
}

// =====================================================
// 7. CAMERA INITIALIZATION
// =====================================================

bool initCamera() {
  camera_config_t config = {};

  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;

  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;

  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;

  config.xclk_freq_hz = 20000000;

  // The connected sensor rejected PIXFORMAT_JPEG. Keep the camera's
  // native RGB565 output (as in the user's previous working template),
  // then use frame2jpg() to convert frames into JPEG for HTTP/MJPEG.
  config.pixel_format = PIXFORMAT_RGB565;

  // Fixed QVGA capture mode. Do not change sensor framesize after init.
  // Preview downsampling is performed in software instead.
  config.frame_size = CAMERA_FRAME_SIZE;

  // For non-JPEG formats, Espressif recommends a single framebuffer.
  // Multiple buffers run continuous DMA and can cause missing/corrupt RGB data,
  // especially while Wi-Fi is active.
  config.fb_count = 1;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  config.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x\n", err);
    return false;
  }

  sensor_t* sensor = esp_camera_sensor_get();
  if (sensor) {
    Serial.printf("Detected camera sensor PID: 0x%04X\n", sensor->id.PID);
    switch (sensor->id.PID) {
      case 0x26:   Serial.println("Sensor identification: OV2640"); break;
      case 0x76:   Serial.println("Sensor identification: OV7670 (no hardware JPEG)"); break;
      case 0x77:   Serial.println("Sensor identification: OV7725 (no hardware JPEG)"); break;
      case 0x3660: Serial.println("Sensor identification: OV3660"); break;
      case 0x3640: Serial.println("Sensor identification: OV3640"); break;
      case 0x5640: Serial.println("Sensor identification: OV5640"); break;
      default:     Serial.println("Sensor identification: check PID against camera datasheet"); break;
    }
    // Keep the sensor at the initialized QVGA size. Do not call
    // sensor->set_framesize() later; it does not resize the allocated DMA buffers.
  }

  Serial.println("Camera initialized in RGB565 mode");
  Serial.println("Frames will be converted to JPEG in software");
  Serial.println("Frame buffers: 1; fixed RGB565 sensor mode: QVGA 320x240");
  Serial.println("Preview is downsampled to QQVGA in software; sensor framesize remains fixed");
  Serial.printf("PSRAM: %s\n", psramFound() ? "available" : "not detected");
  return true;
}

// =====================================================
// 8. WIFI STATION MODE
// =====================================================

void startWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastReconnectMs = millis();

  Serial.printf("Connecting to Wi-Fi: %s", WIFI_SSID);
  unsigned long started = millis();

  while (WiFi.status() != WL_CONNECTED && millis() - started < 30000) {
    delay(500);
    Serial.print('.');
  }

  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("Wi-Fi connected");
    Serial.print("ESP32 local IP: ");
    Serial.println(WiFi.localIP());
    Serial.print("Backend base URL: ");
    Serial.println(BACKEND_BASE_URL);
  } else {
    Serial.println("Wi-Fi not connected yet; background reconnect will continue");
  }
}

void maintainWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;

  if (millis() - lastReconnectMs >= WIFI_RECONNECT_INTERVAL_MS) {
    lastReconnectMs = millis();
    Serial.println("Wi-Fi disconnected; attempting reconnect");
    WiFi.reconnect();
  }
}

// =====================================================
// 8a. NANO UART WRITES + LIVE DRIVE STATE
// =====================================================

float liveDistanceCm = NAN;
bool liveObstacle = false;
int liveLeft = 0;
int liveRight = 0;
unsigned long liveDistanceMs = 0;
volatile unsigned long lastDriveMs = 0;
volatile bool driveActive = false;

// Every command to the Nano goes through here (loop task, HTTP task and watchdog task all write).
void nanoWriteLine(const char* text) {
  if (uartMutex && xSemaphoreTake(uartMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
    NanoSerial.print(text);
    NanoSerial.print('\n');
    xSemaphoreGive(uartMutex);
  }
}

// Reads a JSON number (or null -> NaN) after "key": in a flat JSON string.
bool jsonNumber(const String& body, const char* key, float* out) {
  String needle = String("\"") + key + "\":";
  int idx = body.indexOf(needle);
  if (idx < 0) return false;
  idx += needle.length();
  while (idx < (int)body.length() && body[idx] == ' ') idx++;
  if (idx >= (int)body.length()) return false;
  if (body[idx] == 'n') { *out = NAN; return true; }
  if (body[idx] == 't') { *out = 1; return true; }
  if (body[idx] == 'f') { *out = 0; return true; }
  *out = body.substring(idx).toFloat();
  return true;
}

// {"t":"d","cm":18.2,"obs":1,"l":120,"r":120} from the Nano while driving (handled locally, not forwarded)
void updateLiveFromFast(const char* line) {
  String s(line);
  float v;
  if (jsonNumber(s, "cm", &v)) liveDistanceCm = v;
  if (jsonNumber(s, "obs", &v)) liveObstacle = v > 0.5f;
  if (jsonNumber(s, "l", &v)) liveLeft = (int)v;
  if (jsonNumber(s, "r", &v)) liveRight = (int)v;
  liveDistanceMs = millis();
}

// Regular 1 Hz telemetry frame (also forwarded to the backend)
void updateLiveFromTelemetry(const String& s) {
  float v;
  if (jsonNumber(s, "distance_cm", &v)) liveDistanceCm = v;
  if (jsonNumber(s, "obstacle", &v)) liveObstacle = v > 0.5f;
  if (jsonNumber(s, "drive_l", &v)) liveLeft = (int)v;
  if (jsonNumber(s, "drive_r", &v)) liveRight = (int)v;
  liveDistanceMs = millis();
}

// =====================================================
// 8b. BACKEND-CONTROLLED SENSOR SWITCHES
// The telemetry response is flat JSON, e.g. {"ok":true,"stored":4,"mq5":0,"mq6":1,"soil":0}
// =====================================================

// Returns 1 for 1/true, 0 for 0/false, -1 if the key is missing.
int parseIntFlag(const String& body, const char* key) {
  String needle = String("\"") + key + "\":";
  int idx = body.indexOf(needle);
  if (idx < 0) return -1;
  idx += needle.length();
  while (idx < (int)body.length() && body[idx] == ' ') idx++;
  if (idx >= (int)body.length()) return -1;
  char c = body[idx];
  if (c == '1' || c == 't') return 1;
  if (c == '0' || c == 'f') return 0;
  return -1;
}

void sendNanoCommand(const char* command) {
  nanoWriteLine(command);
  Serial.printf("Nano command sent: %s\n", command);
}

// Compare what the backend wants with what the Nano last reported and fix any difference.
// Self-healing: if the Nano reboots (it starts with MQ off) the next frame re-applies the desired state.
void reconcileSwitches() {
  if (!telemetryValid) return;
  if (millis() - lastSwitchCommandMs < SWITCH_COMMAND_MIN_INTERVAL_MS) return;

  int reportedMq5 = parseIntFlag(latestTelemetryJson, "mq5_enabled");
  int reportedMq6 = parseIntFlag(latestTelemetryJson, "mq6_enabled");

  if (desiredMq5 >= 0 && reportedMq5 >= 0 && reportedMq5 != desiredMq5) {
    sendNanoCommand(desiredMq5 ? "MQ5=1" : "MQ5=0");
    lastSwitchCommandMs = millis();
    return;
  }
  if (desiredMq6 >= 0 && reportedMq6 >= 0 && reportedMq6 != desiredMq6) {
    sendNanoCommand(desiredMq6 ? "MQ6=1" : "MQ6=0");
    lastSwitchCommandMs = millis();
  }
}

// =====================================================
// 8c. DRIVE CONTROL SERVER (port 82, its own FreeRTOS task)
// Runs independently of loop(), so camera/telemetry uploads never delay joystick commands.
//   POST /api/drive   {"throttle":-1..1,"steer":-1..1}  or  {"left":-230..230,"right":-230..230}
//   POST /api/stop
//   POST /api/config  {"obstacle_cm":5..100}
//   GET  /api/state   -> {"distance_cm":..,"obstacle":..,"driving":..,"left":..,"right":..,"age_ms":..}
// All require header X-Control-Key.
// =====================================================

static bool controlAuthorized(httpd_req_t* req) {
  char key[64] = {0};
  if (httpd_req_get_hdr_value_str(req, "X-Control-Key", key, sizeof(key)) != ESP_OK) return false;
  return strcmp(key, CONTROL_KEY) == 0;
}

static esp_err_t sendJson(httpd_req_t* req, const char* status, const char* body) {
  httpd_resp_set_status(req, status);
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, body, HTTPD_RESP_USE_STRLEN);
}

static bool readRequestBody(httpd_req_t* req, String& out) {
  size_t total = req->content_len;
  if (total > 256) return false;
  if (total == 0) return true;
  char buf[257];
  size_t got = 0;
  while (got < total) {
    int r = httpd_req_recv(req, buf + got, total - got);
    if (r <= 0) return false;
    got += r;
  }
  buf[got] = '\0';
  out = String(buf);
  return true;
}

static esp_err_t driveHandler(httpd_req_t* req) {
  if (!controlAuthorized(req)) return sendJson(req, "401 Unauthorized", "{\"ok\":false,\"error\":\"unauthorized\"}");

  String body;
  if (!readRequestBody(req, body)) return sendJson(req, "400 Bad Request", "{\"ok\":false,\"error\":\"bad body\"}");

  float left = 0, right = 0, throttle = 0, steer = 0;
  bool tank = jsonNumber(body, "left", &left) && jsonNumber(body, "right", &right);

  if (!tank) {
    if (!jsonNumber(body, "throttle", &throttle)) {
      return sendJson(req, "400 Bad Request", "{\"ok\":false,\"error\":\"throttle or left/right required\"}");
    }
    jsonNumber(body, "steer", &steer);
    throttle = constrain(throttle, -1.0f, 1.0f);
    steer = constrain(steer, -1.0f, 1.0f);
    left = throttle + steer;
    right = throttle - steer;
    float peak = fmaxf(fabsf(left), fabsf(right));
    if (peak > 1.0f) { left /= peak; right /= peak; }
    left *= MAX_DRIVE_PWM;
    right *= MAX_DRIVE_PWM;
  }

  int l = constrain((int)lroundf(left), -MAX_DRIVE_PWM, MAX_DRIVE_PWM);
  int r = constrain((int)lroundf(right), -MAX_DRIVE_PWM, MAX_DRIVE_PWM);

  char cmd[24];
  snprintf(cmd, sizeof(cmd), "D%d,%d", l, r);
  nanoWriteLine(cmd);
  lastDriveMs = millis();
  driveActive = (l != 0 || r != 0);

  char resp[64];
  snprintf(resp, sizeof(resp), "{\"ok\":true,\"left\":%d,\"right\":%d}", l, r);
  return sendJson(req, "200 OK", resp);
}

static esp_err_t stopHandler(httpd_req_t* req) {
  if (!controlAuthorized(req)) return sendJson(req, "401 Unauthorized", "{\"ok\":false,\"error\":\"unauthorized\"}");
  nanoWriteLine("S");
  driveActive = false;
  return sendJson(req, "200 OK", "{\"ok\":true}");
}

static esp_err_t configHandler(httpd_req_t* req) {
  if (!controlAuthorized(req)) return sendJson(req, "401 Unauthorized", "{\"ok\":false,\"error\":\"unauthorized\"}");
  String body;
  if (!readRequestBody(req, body)) return sendJson(req, "400 Bad Request", "{\"ok\":false}");
  float cm;
  if (!jsonNumber(body, "obstacle_cm", &cm)) return sendJson(req, "400 Bad Request", "{\"ok\":false,\"error\":\"obstacle_cm required\"}");
  int v = constrain((int)lroundf(cm), 5, 100);
  char cmd[16];
  snprintf(cmd, sizeof(cmd), "OBS=%d", v);
  nanoWriteLine(cmd);
  char resp[48];
  snprintf(resp, sizeof(resp), "{\"ok\":true,\"obstacle_cm\":%d}", v);
  return sendJson(req, "200 OK", resp);
}

static esp_err_t stateHandler(httpd_req_t* req) {
  if (!controlAuthorized(req)) return sendJson(req, "401 Unauthorized", "{\"ok\":false,\"error\":\"unauthorized\"}");
  char dist[16];
  if (isnan(liveDistanceCm)) strcpy(dist, "null"); else snprintf(dist, sizeof(dist), "%.1f", liveDistanceCm);
  unsigned long age = liveDistanceMs ? (millis() - liveDistanceMs) : 999999UL;
  char resp[176];
  snprintf(resp, sizeof(resp),
           "{\"distance_cm\":%s,\"obstacle\":%s,\"driving\":%s,\"left\":%d,\"right\":%d,\"age_ms\":%lu}",
           dist, liveObstacle ? "true" : "false", driveActive ? "true" : "false", liveLeft, liveRight, age);
  return sendJson(req, "200 OK", resp);
}

void startControlServer() {
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = 82;
  config.ctrl_port = 32770;
  config.max_uri_handlers = 6;
  config.stack_size = 6144;

  if (httpd_start(&controlServer, &config) != ESP_OK) {
    Serial.println("Failed to start drive control server");
    return;
  }

  httpd_uri_t drive = {};
  drive.uri = "/api/drive"; drive.method = HTTP_POST; drive.handler = driveHandler;
  httpd_register_uri_handler(controlServer, &drive);

  httpd_uri_t stop = {};
  stop.uri = "/api/stop"; stop.method = HTTP_POST; stop.handler = stopHandler;
  httpd_register_uri_handler(controlServer, &stop);

  httpd_uri_t cfg = {};
  cfg.uri = "/api/config"; cfg.method = HTTP_POST; cfg.handler = configHandler;
  httpd_register_uri_handler(controlServer, &cfg);

  httpd_uri_t state = {};
  state.uri = "/api/state"; state.method = HTTP_GET; state.handler = stateHandler;
  httpd_register_uri_handler(controlServer, &state);

  Serial.println("Drive control server started on port 82");
}

// Stops the rover if the phone goes quiet (app closed, Wi-Fi drop). The Nano has its own, longer failsafe.
void driveWatchdogTask(void*) {
  for (;;) {
    if (driveActive && (millis() - lastDriveMs > DRIVE_FAILSAFE_MS)) {
      nanoWriteLine("S");
      driveActive = false;
      Serial.println("Drive failsafe: stop sent");
    }
    vTaskDelay(pdMS_TO_TICKS(50));
  }
}

// =====================================================
// 9. BACKEND HTTP HELPERS
// =====================================================

bool postTelemetry(const String& payload) {
  if (WiFi.status() != WL_CONNECTED) return false;

  WiFiClient client;
  HTTPClient http;
  String url = String(BACKEND_BASE_URL) + TELEMETRY_PATH;

  http.setTimeout(5000);
  if (!http.begin(client, url)) {
    Serial.println("Telemetry HTTP begin failed");
    return false;
  }

  http.addHeader("Content-Type", "application/json");
  http.addHeader(DEVICE_HEADER, DEVICE_KEY);
  int code = http.POST((uint8_t*)payload.c_str(), payload.length());

  Serial.printf("Telemetry POST HTTP code: %d\n", code);
  if (code > 0) {
    String response = http.getString();
    Serial.print("Telemetry backend response: ");
    Serial.println(response);
    if (code >= 200 && code < 300) {
      desiredMq5 = parseIntFlag(response, "mq5");
      desiredMq6 = parseIntFlag(response, "mq6");
    }
  } else {
    Serial.printf("Telemetry POST error: %s\n", HTTPClient::errorToString(code).c_str());
  }

  http.end();
  return code >= 200 && code < 300;
}

bool postJpeg(const String& path, uint8_t* buffer, size_t length) {
  if (WiFi.status() != WL_CONNECTED || buffer == nullptr || length == 0) {
    return false;
  }

  WiFiClient client;
  HTTPClient http;
  String url = String(BACKEND_BASE_URL) + path;

  http.setTimeout(10000);
  if (!http.begin(client, url)) {
    Serial.println("Image HTTP begin failed");
    return false;
  }

  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader(DEVICE_HEADER, DEVICE_KEY);
  int code = http.POST(buffer, length);

  Serial.printf("Image POST %s -> HTTP %d (%u bytes)\n", path.c_str(), code, (unsigned int)length);
  if (code > 0) {
    String response = http.getString();
    Serial.print("Image backend response: ");
    Serial.println(response);
  } else {
    Serial.printf("Image POST error: %s\n", HTTPClient::errorToString(code).c_str());
  }

  http.end();
  return code >= 200 && code < 300;
}

// =====================================================
// 10. RECEIVE NANO JSON TELEMETRY
// =====================================================

void processNanoLine(char* line) {
  // Current Nano firmware sends one JSON object per line.
  // Forward the JSON unchanged to the laptop backend.
  if (line[0] != '{' || line[strlen(line) - 1] != '}') {
    Serial.print("Ignoring non-JSON Nano line: ");
    Serial.println(line);
    return;
  }

  // Fast distance line from the Nano while driving: use locally, do not forward to the backend.
  if (strstr(line, "\"t\":\"d\"") != nullptr) {
    updateLiveFromFast(line);
    return;
  }

  latestTelemetryJson = String(line);
  updateLiveFromTelemetry(latestTelemetryJson);
  telemetryValid = true;
  lastTelemetryMs = millis();

  Serial.print("Nano telemetry: ");
  Serial.println(latestTelemetryJson);

  if (WiFi.status() == WL_CONNECTED) {
    postTelemetry(latestTelemetryJson);
  } else {
    Serial.println("Telemetry received, but Wi-Fi is disconnected; not uploaded");
  }
}

void readNanoSerial() {
  while (NanoSerial.available()) {
    char c = (char)NanoSerial.read();

    if (c == '\r') continue;

    if (c == '\n') {
      telemetryLine[telemetryLineLength] = '\0';
      if (telemetryLineLength > 0) processNanoLine(telemetryLine);
      telemetryLineLength = 0;
    } else if (telemetryLineLength < sizeof(telemetryLine) - 1) {
      telemetryLine[telemetryLineLength++] = c;
    } else {
      telemetryLineLength = 0;
      Serial.println("Nano UART line exceeded buffer; discarded");
    }
  }
}

// =====================================================
// 11. LOW-RESOLUTION IMAGE UPLOAD TO LAPTOP BACKEND
// =====================================================

void uploadLowResolutionFrame() {
  if (!cameraReady || WiFi.status() != WL_CONNECTED) return;

  if (xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(3000)) != pdTRUE) {
    Serial.println("Camera busy; skipping low-resolution upload");
    return;
  }

  camera_fb_t* frame = esp_camera_fb_get();
  if (!frame) {
    Serial.println("Low-resolution camera capture failed");
    xSemaphoreGive(cameraMutex);
    return;
  }

  uint8_t* jpgBuffer = nullptr;
  size_t jpgLength = 0;
  bool converted = makePreviewJpeg(frame, &jpgBuffer, &jpgLength);

  Serial.printf("Camera frame: %dx%d, format=%d, %u bytes\n",
                frame->width, frame->height, frame->format, (unsigned int)frame->len);
  esp_camera_fb_return(frame);
  xSemaphoreGive(cameraMutex);

  if (!converted || jpgBuffer == nullptr || jpgLength == 0) {
    Serial.println("RGB565-to-JPEG conversion failed for preview");
    if (jpgBuffer) free(jpgBuffer);
    return;
  }

  // Do the network upload after releasing the camera lock so the local
  // MJPEG stream or a high-quality capture is not blocked by HTTP latency.
  bool ok = postJpeg(LOW_IMAGE_PATH, jpgBuffer, jpgLength);
  Serial.printf("Converted preview JPEG: %u bytes\n", (unsigned int)jpgLength);
  free(jpgBuffer);

  Serial.println(ok ? "Low-resolution frame uploaded" : "Low-resolution frame upload failed");
}

// =====================================================
// 12. HIGH-RESOLUTION CAPTURE AND BACKEND UPLOAD
// =====================================================

bool captureHighAndUpload(int requestId) {
  if (!cameraReady || WiFi.status() != WL_CONNECTED) return false;

  if (xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(5000)) != pdTRUE) {
    Serial.println("Camera busy; cannot perform high-quality capture");
    return false;
  }

  // Capture at the fixed QVGA resolution allocated during init.
  // Better image quality is achieved by using a higher software JPEG quality,
  // not by changing the sensor framesize at runtime.
  camera_fb_t* frame = esp_camera_fb_get();
  if (!frame) {
    Serial.println("High-quality capture failed");
    xSemaphoreGive(cameraMutex);
    return false;
  }

  Serial.printf("High-quality source frame: %dx%d, format=%d, %u bytes\n",
                frame->width, frame->height, frame->format, (unsigned int)frame->len);

  uint8_t* jpgBuffer = nullptr;
  size_t jpgLength = 0;
  bool converted = frame2jpg(frame, HIGH_JPEG_QUALITY, &jpgBuffer, &jpgLength);
  esp_camera_fb_return(frame);
  xSemaphoreGive(cameraMutex);

  if (!converted || jpgBuffer == nullptr || jpgLength == 0) {
    Serial.println("RGB565-to-JPEG conversion failed for high-quality image");
    if (jpgBuffer) free(jpgBuffer);
    return false;
  }

  String path = String(HIGH_IMAGE_PATH) + "?request_id=" + String(requestId);
  bool ok = postJpeg(path, jpgBuffer, jpgLength);
  Serial.printf("High-quality JPEG: %u bytes\n", (unsigned int)jpgLength);
  free(jpgBuffer);

  Serial.println(ok ? "High-quality image uploaded" : "High-quality image upload failed");
  return ok;
}

// =====================================================
// 13. POLL BACKEND FOR CAPTURE REQUESTS
// =====================================================

int pollBackendCaptureCommand() {
  if (WiFi.status() != WL_CONNECTED) return 0;

  WiFiClient client;
  HTTPClient http;
  String url = String(BACKEND_BASE_URL) + COMMAND_PATH;

  http.setTimeout(3000);
  if (!http.begin(client, url)) return 0;

  http.addHeader(DEVICE_HEADER, DEVICE_KEY);
  int code = http.GET();
  int requestId = 0;

  if (code == 200) {
    String body = http.getString();
    body.trim();
    requestId = body.toInt();
  } else if (code < 0) {
    Serial.printf("Capture command poll error: %s\n", HTTPClient::errorToString(code).c_str());
  }

  http.end();
  return requestId;
}

// =====================================================
// 14. LOCAL ESP32 WEB ENDPOINTS
// =====================================================

void handleRoot() {
  webServer.send_P(200, "text/html", INDEX_HTML);
}

void handleData() {
  bool fresh = telemetryValid && (millis() - lastTelemetryMs < 6000);

  String response = latestTelemetryJson;
  if (!telemetryValid) {
    response = "{\"status\":\"waiting_for_nano\",\"telemetryFresh\":false}";
  } else if (!fresh) {
    // Keep the Nano's JSON fields intact and expose freshness in a header.
    webServer.sendHeader("X-Telemetry-Fresh", "false");
  } else {
    webServer.sendHeader("X-Telemetry-Fresh", "true");
  }

  webServer.sendHeader("Cache-Control", "no-store");
  webServer.send(200, "application/json", response);
}

void handleLocalCapture() {
  if (!cameraReady) {
    webServer.send(503, "text/plain", "Camera not initialized");
    return;
  }

  if (xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(5000)) != pdTRUE) {
    webServer.send(503, "text/plain", "Camera busy; try again");
    return;
  }

  // Same fixed QVGA sensor resolution; only JPEG quality differs.
  camera_fb_t* frame = esp_camera_fb_get();
  if (!frame) {
    xSemaphoreGive(cameraMutex);
    webServer.send(500, "text/plain", "Snapshot capture failed");
    return;
  }

  uint8_t* jpgBuffer = nullptr;
  size_t jpgLength = 0;
  bool converted = frame2jpg(frame, HIGH_JPEG_QUALITY, &jpgBuffer, &jpgLength);
  esp_camera_fb_return(frame);
  xSemaphoreGive(cameraMutex);

  if (!converted || jpgBuffer == nullptr || jpgLength == 0) {
    if (jpgBuffer) free(jpgBuffer);
    webServer.send(500, "text/plain", "RGB565-to-JPEG conversion failed");
    return;
  }

  WiFiClient client = webServer.client();
  webServer.setContentLength(jpgLength);
  webServer.send(200, "image/jpeg", "");

  size_t written = 0;
  while (written < jpgLength && client.connected()) {
    size_t amount = client.write(jpgBuffer + written, jpgLength - written);
    if (amount == 0) break;
    written += amount;
  }

  free(jpgBuffer);
}

void startLocalWebServer() {
  webServer.on("/", HTTP_GET, handleRoot);
  webServer.on("/data", HTTP_GET, handleData);
  webServer.on("/capture", HTTP_GET, handleLocalCapture);
  webServer.begin();
  Serial.println("Local web server started on port 80");
}

// =====================================================
// 15. SETUP
// =====================================================

void setup() {
  Serial.begin(115200);
  delay(300);

  NanoSerial.begin(UART_BAUD, SERIAL_8N1, UART_RX_PIN, UART_TX_PIN);
  Serial.println("Nano UART1 started on GPIO13 RX / GPIO14 TX");
  uartMutex = xSemaphoreCreateMutex();

  cameraMutex = xSemaphoreCreateMutex();
  if (!cameraMutex) {
    Serial.println("Failed to create camera mutex");
    while (true) delay(1000);
  }

  cameraReady = initCamera();
  if (!cameraReady) {
    Serial.println("Camera failed to initialize. Check board, PSRAM, power and camera ribbon.");
    while (true) delay(1000);
  }

  startWiFi();
  startLocalWebServer();
  startStreamServer();
  startControlServer();
  xTaskCreatePinnedToCore(driveWatchdogTask, "driveWatchdog", 3072, nullptr, 1, nullptr, 0);

  Serial.println();
  Serial.println("GAIA Rover ESP32-CAM ready");
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Local dashboard: http://");
    Serial.println(WiFi.localIP());
    Serial.print("Local MJPEG stream: http://");
    Serial.print(WiFi.localIP());
    Serial.println(":81/stream");
  }
  Serial.print("Laptop backend: ");
  Serial.println(BACKEND_BASE_URL);
}

// =====================================================
// 16. MAIN LOOP
// =====================================================

void loop() {
  // Keep the existing local diagnostic server responsive.
  webServer.handleClient();

  // Read the Nano's newline-delimited JSON telemetry.
  readNanoSerial();

  // Maintain Station Mode connectivity.
  maintainWiFi();

  // Apply backend-requested MQ5/MQ6 power state to the Nano.
  reconcileSwitches();

  if (WiFi.status() != WL_CONNECTED) {
    delay(2);
    return;
  }

  unsigned long now = millis();

  // Upload a small JPEG preview periodically.
  if (now - lastLowUploadMs >= LOW_UPLOAD_INTERVAL_MS) {
    lastLowUploadMs = now;
    uploadLowResolutionFrame();
  }

  // Check whether the laptop dashboard requested a high-quality photo.
  if (now - lastCommandPollMs >= COMMAND_POLL_INTERVAL_MS) {
    lastCommandPollMs = now;

    int requestId = pollBackendCaptureCommand();
    if (requestId > 0 && requestId > lastCompletedCaptureId) {
      Serial.printf("Backend requested high-resolution capture ID %d\n", requestId);
      if (captureHighAndUpload(requestId)) {
        lastCompletedCaptureId = requestId;
      }
    }
  }

  delay(2);
}
