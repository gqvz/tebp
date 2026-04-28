#include <WiFi.h>

const char* ssid = "ESP_LAN";
const char* password = "12345678";

void setup() {
  Serial.begin(115200);

  WiFi.softAP(ssid, password, 13);

  IPAddress IP = WiFi.softAPIP();
  Serial.println(IP); // usually 192.168.4.1

  Serial.println("AP Started");
}

void loop() {

}