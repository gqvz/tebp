/**
 * ESP32 — steady Wi-Fi traffic for Nexmon CSI on a fixed channel.
 *
 * Set WIFI_MODE to 0 for SoftAP (fixed channel), 1 for STA + UDP pings to gateway.
 * Put the SoftAP MAC or STA MAC into makecsiparams -m on the Raspberry Pi.
 *
 * Arduino IDE: Board ESP32 Dev Module; install esp32 by Espressif.
 */
#include <WiFi.h>
#include <WiFiUdp.h>

// ---- User config ----
#define WIFI_MODE 0 /* 0 = SoftAP only, 1 = STA */

#define SOFTAP_SSID "tebp-csi-tx"
#define SOFTAP_PASS "tebp12345"
#define SOFTAP_CHANNEL 6

#define STA_SSID "your-router-ssid"
#define STA_PASS "your-router-password"
#define PING_IP IPAddress(192, 168, 1, 1)
#define PING_PORT 12345

#define PAYLOAD_INTERVAL_MS 20
// ---------------------

WiFiUDP udp;
uint8_t payload[64];

void setup() {
  Serial.begin(115200);
  for (size_t i = 0; i < sizeof(payload); i++) payload[i] = (uint8_t)(i ^ 0x5A);

#if WIFI_MODE == 0
  WiFi.mode(WIFI_AP);
  if (!WiFi.softAP(SOFTAP_SSID, SOFTAP_PASS, SOFTAP_CHANNEL, 0, 4)) {
    Serial.println("softAP failed");
    while (true) delay(1000);
  }
  Serial.print("SoftAP "); Serial.print(SOFTAP_SSID);
  Serial.print(" ch="); Serial.println(SOFTAP_CHANNEL);
#else
  WiFi.mode(WIFI_STA);
  WiFi.begin(STA_SSID, STA_PASS);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.print("STA IP "); Serial.println(WiFi.localIP());
#endif

  Serial.print("MAC: ");
  Serial.println(WiFi.macAddress());
  udp.begin(0);
}

void loop() {
#if WIFI_MODE == 1
  udp.beginPacket(PING_IP, PING_PORT);
  udp.write(payload, sizeof(payload));
  udp.endPacket();
#endif
  delay(PAYLOAD_INTERVAL_MS);
}
