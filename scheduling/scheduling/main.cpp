/*
 * ESP32-S3 RFID Access Control System - Complete Updated Version
 * ================================================================
 * Features:
 * - Dual WiFi Mode (AP + Station always active)
 * - Web-based configuration interface
 * - RFID card scanning with proper initialization
 * - Django server integration
 * - Access control and registration modes
 * - Relay control for door locks
 * - Real-time status monitoring
 * 
 * Version: 2.0 - Fixed RFID Detection & Improved Diagnostics
 * Author: ESP32 RFID Team
 * Date: 2024
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <SPI.h>
#include <MFRC522.h>
#include <ArduinoJson.h>
#include <Preferences.h>

// ═══════════════════════════════════════════════════════════════
// DEVICE CONFIGURATION
// ═══════════════════════════════════════════════════════════════
const char* DEVICE_ID = "ESP32-001";
const char* DEVICE_NAME = "EB 202 CONTROLLER";
const char* FIRMWARE_VERSION = "2.0";

// ═══════════════════════════════════════════════════════════════
// ACCESS POINT SETTINGS (Always Active for Configuration)
// ═══════════════════════════════════════════════════════════════
const char* AP_SSID = "ESP32-RFID-Setup";
const char* AP_PASSWORD = "12345678";

// ═══════════════════════════════════════════════════════════════
// PIN CONFIGURATION - ESP32-S3
// ═══════════════════════════════════════════════════════════════
#define RST_PIN     9    // RFID Reset Pin
#define SS_PIN      10   // RFID Chip Select Pin
#define MOSI_PIN    11   // SPI MOSI
#define SCK_PIN     12   // SPI Clock
#define MISO_PIN    13   // SPI MISO
#define RELAY_PIN   4    // Door Lock Relay

// ═══════════════════════════════════════════════════════════════
// SYSTEM TIMING SETTINGS (milliseconds)
// ═══════════════════════════════════════════════════════════════
#define DOOR_UNLOCK_TIME 10000        // Door stays unlocked for 10 seconds
#define MODE_CHECK_INTERVAL 10000       // Check registration mode every 2 seconds
#define HEARTBEAT_INTERVAL 5000        // Status heartbeat every 5 seconds
#define WIFI_TIMEOUT 15000             // WiFi connection timeout
#define WIFI_RETRY_INTERVAL 30000      // Retry WiFi every 30 seconds if disconnected
#define SCAN_COOLDOWN 2000             // Prevent duplicate scans within 2 seconds

// ═══════════════════════════════════════════════════════════════
// GLOBAL OBJECTS
// ═══════════════════════════════════════════════════════════════
MFRC522 mfrc522(SS_PIN, RST_PIN);     // RFID reader instance
Preferences preferences;               // Non-volatile storage
WebServer server(80);                  // Web server on port 80

// ═══════════════════════════════════════════════════════════════
// GLOBAL VARIABLES - Server Configuration
// ═══════════════════════════════════════════════════════════════
String serverIP = "192.168.254.100";  // Django server IP
int serverPort = 8000;                 // Django server port

// ═══════════════════════════════════════════════════════════════
// GLOBAL VARIABLES - System State
// ═══════════════════════════════════════════════════════════════
bool registrationMode = false;         // Registration mode flag
bool wifiConnected = false;            // WiFi connection status
bool rfidReaderOK = false;             // RFID reader health status

// ═══════════════════════════════════════════════════════════════
// GLOBAL VARIABLES - Statistics & Timing
// ═══════════════════════════════════════════════════════════════
unsigned long lastModeCheck = 0;
unsigned long lastHeartbeat = 0;
unsigned long systemStartTime = 0;
unsigned long lastScanTime = 0;

int totalScans = 0;
int accessGranted = 0;
int accessDenied = 0;

String lastScannedUID = "";
String lastUID = "";
String assignedRoom = "Not loaded";

// ═══════════════════════════════════════════════════════════════
// FUNCTION DECLARATIONS
// ═══════════════════════════════════════════════════════════════

// WiFi Functions
void startAccessPoint();
void connectToWiFi(String ssid, String password);
void saveWiFiCredentials(String ssid, String password);
bool loadWiFiCredentials(String &ssid, String &password);

// Server Configuration
void saveServerConfig(String ip, int port);
bool loadServerConfig();
bool isServerOnline();
String getServerUrl(String endpoint);

// Web Server
void setupWebServer();
void handleRoot();
void handleSetup();
void handleServerSetup();
void handleStatus();
void handleSaveWiFi();
void handleSaveServer();
void handleTestServer();
void handleScanWiFi();

// RFID Functions
bool initRFID();
String getCardUID();
void handleAccessCheck(String uid);
void handleRegistration(String uid);
void checkRegistrationModeFromServer();

// Hardware Control
void unlockDoor();
void blinkRelay(int times);

// Utility Functions
void showDeviceInfo();
void showWiringDiagram();
String getUptime();

// ═══════════════════════════════════════════════════════════════
// SETUP FUNCTION
// ═══════════════════════════════════════════════════════════════
void setup() {
  // Initialize serial communication
  Serial.begin(115200);
  delay(1000);
  
  systemStartTime = millis();
  
  // Display startup banner
  Serial.println("\n\n╔═══════════════════════════════════════════════════════╗");
  Serial.println("║       ESP32 RFID ACCESS CONTROL SYSTEM               ║");
  Serial.println("║       Dual Mode WiFi (AP + Station)                  ║");
  Serial.println("║       Version " + String(FIRMWARE_VERSION) + "                                        ║");
  Serial.println("╚═══════════════════════════════════════════════════════╝\n");
  
  showDeviceInfo();
  
  // ═══════════════════════════════════════════════════════════
  // INITIALIZE HARDWARE
  // ═══════════════════════════════════════════════════════════
  
  Serial.println("[1/6] Initializing Relay...");
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, HIGH);  // HIGH = locked
  Serial.println("      ✓ Relay initialized (Door locked)");
  
  Serial.println("\n[2/6] Initializing RFID Reader...");
  rfidReaderOK = initRFID();
  
  if (!rfidReaderOK) {
    Serial.println("\n      ⚠ WARNING: RFID Reader initialization failed!");
    Serial.println("      System will continue but card scanning won't work.");
    Serial.println("      Please check wiring and reboot.\n");
    blinkRelay(5); // Error indication
  }
  
  // ═══════════════════════════════════════════════════════════
  // INITIALIZE STORAGE
  // ═══════════════════════════════════════════════════════════
  
  Serial.println("[3/6] Loading Configuration...");
  preferences.begin("rfid-config", false);
  
  bool serverLoaded = loadServerConfig();
  if (serverLoaded) {
    Serial.println("      ✓ Server config loaded: " + serverIP + ":" + String(serverPort));
  } else {
    Serial.println("      ! Using default server: " + serverIP + ":" + String(serverPort));
  }
  
  // ═══════════════════════════════════════════════════════════
  // INITIALIZE WIFI
  // ═══════════════════════════════════════════════════════════
  
  Serial.println("\n[4/6] Initializing WiFi...");
  WiFi.mode(WIFI_AP_STA);  // Enable both AP and Station modes
  
  // Start Access Point (always active)
  startAccessPoint();
  
  // Try to connect to saved WiFi network
  String savedSSID, savedPassword;
  if (loadWiFiCredentials(savedSSID, savedPassword)) {
    Serial.println("\n      Found saved WiFi credentials");
    connectToWiFi(savedSSID, savedPassword);
  } else {
    Serial.println("      ! No saved WiFi credentials");
    Serial.println("      Configure at: http://192.168.4.1/setup");
  }
  
  // ═══════════════════════════════════════════════════════════
  // INITIALIZE WEB SERVER
  // ═══════════════════════════════════════════════════════════
  
  Serial.println("\n[5/6] Starting Web Server...");
  setupWebServer();
  
  // ═══════════════════════════════════════════════════════════
  // SYSTEM READY
  // ═══════════════════════════════════════════════════════════
  
  Serial.println("\n[6/6] Final System Check...");
  
  Serial.println("\n╔═══════════════════════════════════════════════════════╗");
  Serial.println("║                  SYSTEM READY                         ║");
  Serial.println("╠═══════════════════════════════════════════════════════╣");
  Serial.println("║  Configuration Interface:                            ║");
  Serial.println("║    AP Mode:  http://192.168.4.1                      ║");
  
  if (wifiConnected) {
    String ipLine = "║    WiFi IP:  http://" + WiFi.localIP().toString();
    while (ipLine.length() < 54) {
      ipLine += " ";
    }
    ipLine += "║";
    Serial.println(ipLine);
  }
  
  Serial.println("║                                                       ║");
  
  Serial.println("║  Component Status:                                   ║");
  Serial.print("║    WiFi:   ");
  Serial.println(wifiConnected ? "✓ Connected                              ║" : "✗ Disconnected                           ║");
  Serial.print("║    Server: ");
  Serial.println(isServerOnline() ? "✓ Online                                 ║" : "✗ Offline                                ║");
  Serial.print("║    RFID:   ");
  Serial.println(rfidReaderOK ? "✓ Ready                                  ║" : "✗ NOT WORKING                            ║");
  Serial.println("╚═══════════════════════════════════════════════════════╝\n");
  
  if (!rfidReaderOK) {
    showWiringDiagram();
  }
  
  Serial.println("Waiting for RFID cards...\n");
}

// ═══════════════════════════════════════════════════════════════
// MAIN LOOP
// ═══════════════════════════════════════════════════════════════
void loop() {
  static unsigned long lastWiFiCheck = 0;
  
  // ═══════════════════════════════════════════════════════════
  // Handle Web Server Requests
  // ═══════════════════════════════════════════════════════════
  server.handleClient();
  
  // ═══════════════════════════════════════════════════════════
  // WiFi Connection Management
  // ═══════════════════════════════════════════════════════════
  
  // Check if WiFi connection was lost
  if (wifiConnected && WiFi.status() != WL_CONNECTED) {
    Serial.println("\n[!] WiFi connection lost");
    wifiConnected = false;
  } 
  // Check if WiFi reconnected
  else if (!wifiConnected && WiFi.status() == WL_CONNECTED) {
    Serial.println("\n[+] WiFi reconnected!");
    Serial.println("    IP: " + WiFi.localIP().toString());
    wifiConnected = true;
  }
  
  // Attempt to reconnect WiFi periodically if disconnected
  if (!wifiConnected && millis() - lastWiFiCheck > WIFI_RETRY_INTERVAL) {
    String ssid, password;
    if (loadWiFiCredentials(ssid, password)) {
      Serial.println("\n[*] Attempting WiFi reconnection...");
      connectToWiFi(ssid, password);
    }
    lastWiFiCheck = millis();
  }
  
  // ═══════════════════════════════════════════════════════════
  // Check Registration Mode from Server
  // ═══════════════════════════════════════════════════════════
  if (wifiConnected && millis() - lastModeCheck > MODE_CHECK_INTERVAL) {
    checkRegistrationModeFromServer();
    lastModeCheck = millis();
  }
  
  // ═══════════════════════════════════════════════════════════
  // Status Heartbeat (minimal output to avoid spam)
  // ═══════════════════════════════════════════════════════════
  if (millis() - lastHeartbeat > HEARTBEAT_INTERVAL) {
    Serial.print("♥ ");
    Serial.print(DEVICE_ID);
    Serial.print(" | WiFi:");
    Serial.print(wifiConnected ? "✓" : "✗");
    Serial.print(" | Server:");
    Serial.print(isServerOnline() ? "✓" : "✗");
    Serial.print(" | RFID:");
    Serial.print(rfidReaderOK ? "✓" : "✗");
    Serial.print(" | Scans:");
    Serial.print(totalScans);
    Serial.print(" | Mode:");
    Serial.print(registrationMode ? "REG" : "ACC");
    Serial.print("   \r");  // Carriage return to overwrite line
    lastHeartbeat = millis();
  }
  
  // ═══════════════════════════════════════════════════════════
  // RFID Card Scanning
  // ═══════════════════════════════════════════════════════════
  
  // Skip scanning if RFID reader is not working
  if (!rfidReaderOK) {
    delay(100);
    return;
  }
  
  // Check for new card
  if (!mfrc522.PICC_IsNewCardPresent()) {
    delay(50);
    return;
  }
  
  // Try to read card serial
  if (!mfrc522.PICC_ReadCardSerial()) {
    delay(50);
    return;
  }
  
  // Get card UID
  String uid = getCardUID();
  
  // Debounce - prevent duplicate scans of same card
  if (uid == lastScannedUID && (millis() - lastScanTime) < SCAN_COOLDOWN) {
    mfrc522.PICC_HaltA();
    mfrc522.PCD_StopCrypto1();
    return;
  }
  
  // Update scan statistics
  totalScans++;
  lastScannedUID = uid;
  lastScanTime = millis();
  
  // Display scan info
  Serial.println("\n╔═══════════════════════════════════════╗");
  Serial.println("║         CARD DETECTED                 ║");
  Serial.println("╠═══════════════════════════════════════╣");
  Serial.println("║  UID:     " + uid + "                 ║");
  Serial.println("║  Scan #:  " + String(totalScans) + "                             ║");
  Serial.println("║  Mode:    " + String(registrationMode ? "REGISTRATION" : "ACCESS CHECK") + "            ║");
  Serial.println("╚═══════════════════════════════════════╝");
  
  // Handle based on current mode
  if (registrationMode) {
    handleRegistration(uid);
  } else {
    handleAccessCheck(uid);
  }
  
  // Stop reading
  mfrc522.PICC_HaltA();
  mfrc522.PCD_StopCrypto1();
  
  delay(100);
}

// ═══════════════════════════════════════════════════════════════
// RFID INITIALIZATION FUNCTION
// ═══════════════════════════════════════════════════════════════
bool initRFID() {
  Serial.println("      Initializing SPI bus...");
  
  // Initialize SPI with custom pins
  SPI.begin(SCK_PIN, MISO_PIN, MOSI_PIN, SS_PIN);
  delay(50);
  
  Serial.println("      Initializing MFRC522...");
  
  // Initialize MFRC522
  mfrc522.PCD_Init();
  delay(100);
  
  // Perform soft reset
  Serial.println("      Performing soft reset...");
  mfrc522.PCD_Reset();
  delay(100);
  
  // Re-initialize after reset
  mfrc522.PCD_Init();
  delay(50);
  
  // Read version register to verify communication
  byte version = mfrc522.PCD_ReadRegister(mfrc522.VersionReg);
  
  Serial.print("      RFID Version Register: 0x");
  Serial.println(version, HEX);
  
  // Check for valid MFRC522 chip versions
  if (version == 0x91) {
    Serial.println("      ✓ MFRC522 v1.0 detected!");
    
    // Configure for optimal performance
    mfrc522.PCD_SetAntennaGain(mfrc522.RxGain_max);
    Serial.println("      ✓ Antenna gain set to maximum");
    
    // Perform self-test
    Serial.println("      Running self-test...");
    bool selfTestResult = mfrc522.PCD_PerformSelfTest();
    
    // Re-initialize after self-test (self-test leaves reader in a different state)
    mfrc522.PCD_Init();
    mfrc522.PCD_SetAntennaGain(mfrc522.RxGain_max);
    
    if (selfTestResult) {
      Serial.println("      ✓ Self-test PASSED!");
    } else {
      Serial.println("      ! Self-test FAILED (reader may still work)");
    }
    
    return true;
  } 
  else if (version == 0x92) {
    Serial.println("      ✓ MFRC522 v2.0 detected!");
    
    mfrc522.PCD_SetAntennaGain(mfrc522.RxGain_max);
    Serial.println("      ✓ Antenna gain set to maximum");
    
    Serial.println("      Running self-test...");
    bool selfTestResult = mfrc522.PCD_PerformSelfTest();
    
    mfrc522.PCD_Init();
    mfrc522.PCD_SetAntennaGain(mfrc522.RxGain_max);
    
    if (selfTestResult) {
      Serial.println("      ✓ Self-test PASSED!");
    } else {
      Serial.println("      ! Self-test FAILED (reader may still work)");
    }
    
    return true;
  } 
  else if (version != 0x00 && version != 0xFF) {
    Serial.print("      ! Unknown chip version: 0x");
    Serial.println(version, HEX);
    Serial.println("      ! Attempting to use anyway...");
    
    mfrc522.PCD_SetAntennaGain(mfrc522.RxGain_max);
    
    return true;
  } 
  else {
    Serial.println("      ✗ RFID Reader NOT detected!");
    Serial.println("      Version register returned: 0x" + String(version, HEX));
    Serial.println("      This usually means:");
    Serial.println("        - Wiring is incorrect");
    Serial.println("        - Wrong voltage (must be 3.3V)");
    Serial.println("        - Faulty RFID module");
    Serial.println("        - Wrong SPI pins in code");
    
    return false;
  }
}

// ═══════════════════════════════════════════════════════════════
// RFID CARD UID READER
// ═══════════════════════════════════════════════════════════════
String getCardUID() {
  String uid = "";
  for (byte i = 0; i < mfrc522.uid.size; i++) {
    if (mfrc522.uid.uidByte[i] < 0x10) {
      uid += "0";
    }
    uid += String(mfrc522.uid.uidByte[i], HEX);
  }
  uid.toUpperCase();
  return uid;
}

// ═══════════════════════════════════════════════════════════════
// ACCESS CHECK HANDLER
// ═══════════════════════════════════════════════════════════════
void handleAccessCheck(String uid) {
  if (!wifiConnected) {
    Serial.println("\n[✗] ACCESS DENIED - No WiFi connection");
    blinkRelay(3);
    accessDenied++;
    return;
  }
  
  Serial.println("\n[*] Checking access with server...");
  
  HTTPClient http;
  String url = getServerUrl("/api/check-access/");
  
  http.begin(url);
  http.addHeader("Content-Type", "application/json");
  http.setTimeout(5000);
  
  // Prepare JSON payload
  StaticJsonDocument<200> doc;
  doc["uid"] = uid;
  doc["device_id"] = DEVICE_ID;
  doc["firmware_version"] = FIRMWARE_VERSION;
  doc["mac_address"] = WiFi.macAddress();
  if (WiFi.status() == WL_CONNECTED) {
    doc["connected_ssid"] = WiFi.SSID();
    doc["ip_address"] = WiFi.localIP().toString();
  }
  
  String payload;
  serializeJson(doc, payload);
  
  // Send POST request
  int httpCode = http.POST(payload);
  String response = http.getString();
  
  if (httpCode > 0) {
    StaticJsonDocument<512> responseDoc;
    
    if (deserializeJson(responseDoc, response) == DeserializationError::Ok) {
      bool access = responseDoc["access"] | false;
      const char* message = responseDoc["message"] | "No message";
      const char* name = responseDoc["name"] | "Unknown";
      
      if (access) {
        Serial.println("\n[✓] ACCESS GRANTED");
        Serial.println("    Name: " + String(name));
        Serial.println("    Message: " + String(message));
        unlockDoor();
        accessGranted++;
      } else {
        Serial.println("\n[✗] ACCESS DENIED");
        Serial.println("    Reason: " + String(message));
        Serial.println("    HTTP: " + String(httpCode));
        blinkRelay(2);
        accessDenied++;
      }
    } else {
      Serial.println("\n[✗] Failed to parse server response");
      Serial.println("    HTTP: " + String(httpCode));
      if (response.length() > 0) {
        Serial.println("    Raw: " + response);
      }
      blinkRelay(3);
      accessDenied++;
    }
  } else {
    Serial.println("\n[✗] Server request failed");
    Serial.println("    HTTPClient error: " + String(httpCode));
    blinkRelay(3);
    accessDenied++;
  }
  
  http.end();
}

// ═══════════════════════════════════════════════════════════════
// REGISTRATION HANDLER
// ═══════════════════════════════════════════════════════════════
void handleRegistration(String uid) {
  Serial.println("\n[*] REGISTRATION MODE - Sending UID to server");
  
  if (wifiConnected) {
    HTTPClient http;
    String url = getServerUrl("/api/report-scanned-uid/");
    
    http.begin(url);
    http.addHeader("Content-Type", "application/json");
    http.setTimeout(5000);
    
    StaticJsonDocument<256> doc;
    doc["uid"] = uid;
    doc["device_id"] = DEVICE_ID;
    doc["firmware_version"] = FIRMWARE_VERSION;

    String payload;
    serializeJson(doc, payload);
    
    int httpCode = http.POST(payload);
    
    if (httpCode == 200) {
      Serial.println("[✓] UID successfully sent to server");
    } else {
      Serial.println("[✗] Failed to send UID (HTTP " + String(httpCode) + ")");
    }
    
    http.end();
  } else {
    Serial.println("[!] No WiFi - Cannot send to server");
  }
  
  // Visual feedback for registration
  Serial.println("[*] Registration confirmed (3 quick blinks)");
  for (int i = 0; i < 3; i++) {
    digitalWrite(RELAY_PIN, LOW);
    delay(100);
    digitalWrite(RELAY_PIN, HIGH);
    delay(100);
  }
}

// ═══════════════════════════════════════════════════════════════
// CHECK REGISTRATION MODE FROM SERVER
// ═══════════════════════════════════════════════════════════════
void checkRegistrationModeFromServer() {
  if (!wifiConnected) return;
  
  HTTPClient http;
  String url = getServerUrl("/api/check-registration-mode/");
  
  http.begin(url);
  http.setTimeout(3000);
  
  int httpCode = http.GET();
  
  if (httpCode == 200) {
    String response = http.getString();
    StaticJsonDocument<128> doc;
    
    if (deserializeJson(doc, response) == DeserializationError::Ok) {
      bool newMode = doc["registration_mode"];
      
      if (newMode != registrationMode) {
        registrationMode = newMode;
        Serial.println("\n[!] Mode changed: " + String(registrationMode ? "REGISTRATION" : "ACCESS CHECK"));
      }
    }
  }
  
  http.end();
}

// ═══════════════════════════════════════════════════════════════
// DOOR UNLOCK FUNCTION
// ═══════════════════════════════════════════════════════════════
void unlockDoor() {
  Serial.println("\n[*] Unlocking door...");
  digitalWrite(RELAY_PIN, LOW);  // LOW = unlocked
  
  Serial.println("[*] Door will remain unlocked for " + String(DOOR_UNLOCK_TIME / 1000) + " seconds");
  
  delay(DOOR_UNLOCK_TIME);
  
  digitalWrite(RELAY_PIN, HIGH);  // HIGH = locked
  Serial.println("[*] Door locked\n");
}

// ═══════════════════════════════════════════════════════════════
// RELAY BLINK FUNCTION (for error indication)
// ═══════════════════════════════════════════════════════════════
void blinkRelay(int times) {
  for (int i = 0; i < times; i++) {
    digitalWrite(RELAY_PIN, LOW);
    delay(150);
    digitalWrite(RELAY_PIN, HIGH);
    delay(300);
  }
}

// ═══════════════════════════════════════════════════════════════
// WIFI FUNCTIONS
// ═══════════════════════════════════════════════════════════════

void startAccessPoint() {
  Serial.println("      Starting Access Point...");
  
  WiFi.softAP(AP_SSID, AP_PASSWORD);
  
  IPAddress apIP = WiFi.softAPIP();
  
  Serial.println("      ✓ Access Point active");
  Serial.println("        SSID:     " + String(AP_SSID));
  Serial.println("        Password: " + String(AP_PASSWORD));
  Serial.println("        IP:       " + apIP.toString());
}

void connectToWiFi(String ssid, String password) {
  if (ssid.length() == 0) {
    Serial.println("      ! No SSID provided");
    return;
  }
  
  Serial.println("      Connecting to: " + ssid);
  
  WiFi.begin(ssid.c_str(), password.c_str());
  
  unsigned long startTime = millis();
  int dots = 0;
  
  while (WiFi.status() != WL_CONNECTED && millis() - startTime < WIFI_TIMEOUT) {
    delay(500);
    Serial.print(".");
    dots++;
    if (dots >= 30) {
      Serial.println();
      dots = 0;
    }
  }
  
  if (dots > 0) Serial.println();
  
  if (WiFi.status() == WL_CONNECTED) {
    wifiConnected = true;
    Serial.println("      ✓ WiFi connected!");
    Serial.println("        SSID: " + WiFi.SSID());
    Serial.println("        IP:   " + WiFi.localIP().toString());
    Serial.println("        RSSI: " + String(WiFi.RSSI()) + " dBm");
    
    // Give network stack time to settle (prevents false "not reachable" warnings)
    Serial.println("      Waiting for network to stabilize...");
    delay(1000);
    
    // Check server connection with retry
    Serial.println("      Checking Django server connection...");
    bool serverReachable = false;
    for (int attempt = 1; attempt <= 3; attempt++) {
      if (isServerOnline()) {
        serverReachable = true;
        break;
      }
      if (attempt < 3) {
        Serial.println("      Retry " + String(attempt) + "/3...");
        delay(1000);
      }
    }
    
    if (serverReachable) {
      Serial.println("      ✓ Django server is reachable");
    } else {
      Serial.println("      ! Django server not reachable");
      Serial.println("        Make sure Django is running: python manage.py runserver 0.0.0.0:8000");
      Serial.println("        Configure at: http://" + WiFi.localIP().toString() + "/server-setup");
    }
  } else {
    wifiConnected = false;
    Serial.println("      ✗ WiFi connection failed");
    Serial.println("        Configure at: http://192.168.4.1/setup");
  }
}

void saveWiFiCredentials(String ssid, String password) {
  preferences.putString("wifi_ssid", ssid);
  preferences.putString("wifi_pass", password);
  Serial.println("💾 WiFi credentials saved to flash");
}

bool loadWiFiCredentials(String &ssid, String &password) {
  ssid = preferences.getString("wifi_ssid", "");
  password = preferences.getString("wifi_pass", "");
  return (ssid.length() > 0);
}

// ═══════════════════════════════════════════════════════════════
// SERVER CONFIGURATION FUNCTIONS
// ═══════════════════════════════════════════════════════════════

void saveServerConfig(String ip, int port) {
  preferences.putString("server_ip", ip);
  preferences.putInt("server_port", port);
  Serial.println("💾 Server config saved: " + ip + ":" + String(port));
}

bool loadServerConfig() {
  String savedIP = preferences.getString("server_ip", "");
  if (savedIP.length() > 0) {
    serverIP = savedIP;
    serverPort = preferences.getInt("server_port", 8000);
    return true;
  }
  return false;
}

bool isServerOnline() {
  if (!wifiConnected) return false;
  
  HTTPClient http;
  String url = getServerUrl("/api/check-registration-mode/");
  
  http.begin(url);
  http.setTimeout(2000);
  
  int httpCode = http.GET();
  http.end();
  
  return (httpCode > 0);
}

String getServerUrl(String endpoint) {
  return "http://" + serverIP + ":" + String(serverPort) + endpoint;
}

// ═══════════════════════════════════════════════════════════════
// WEB SERVER SETUP
// ═══════════════════════════════════════════════════════════════

void setupWebServer() {
  // Register all route handlers
  server.on("/", handleRoot);
  server.on("/setup", handleSetup);
  server.on("/server-setup", handleServerSetup);
  server.on("/status", handleStatus);
  server.on("/save-wifi", handleSaveWiFi);
  server.on("/save-server", handleSaveServer);
  server.on("/test-server", handleTestServer);
  server.on("/scan-wifi", handleScanWiFi);
  
  // Start the server
  server.begin();
  
  Serial.println("      ✓ Web server started on port 80");
  Serial.println("      Available at:");
  Serial.println("        - http://192.168.4.1 (AP Mode)");
  if (wifiConnected) {
    Serial.println("        - http://" + WiFi.localIP().toString() + " (Station Mode)");
  }
}

// ═══════════════════════════════════════════════════════════════
// WEB SERVER HANDLERS
// ═══════════════════════════════════════════════════════════════

void handleRoot() {
  String html = "<!DOCTYPE html><html><head>";
  html += "<meta name='viewport' content='width=device-width, initial-scale=1'>";
  html += "<meta charset='UTF-8'>";
  html += "<title>ESP32 RFID System</title>";
  html += "<style>";
  html += "* { margin: 0; padding: 0; box-sizing: border-box; }";
  html += "body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; padding: 20px; }";
  html += ".container { max-width: 600px; margin: 0 auto; background: white; padding: 30px; border-radius: 20px; box-shadow: 0 10px 40px rgba(0,0,0,0.3); }";
  html += "h1 { color: #667eea; text-align: center; margin-bottom: 10px; font-size: 28px; }";
  html += ".subtitle { text-align: center; color: #6B7280; margin-bottom: 30px; font-size: 14px; }";
  html += ".status-box { background: #F3F4F6; padding: 20px; border-radius: 15px; margin: 20px 0; }";
  html += ".status-item { display: flex; justify-content: space-between; padding: 12px 0; border-bottom: 1px solid #E5E7EB; }";
  html += ".status-item:last-child { border-bottom: none; }";
  html += ".label { font-weight: 600; color: #374151; }";
  html += ".value { color: #1F2937; }";
  html += ".status-ok { color: #10B981; font-weight: bold; }";
  html += ".status-error { color: #EF4444; font-weight: bold; }";
  html += ".btn { display: block; width: 100%; padding: 16px; margin: 10px 0; border: none; border-radius: 12px; font-size: 16px; font-weight: bold; cursor: pointer; transition: all 0.3s; text-decoration: none; text-align: center; }";
  html += ".btn:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,0.15); }";
  html += ".btn-primary { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; }";
  html += ".btn-warning { background: linear-gradient(135deg, #F59E0B 0%, #D97706 100%); color: white; }";
  html += ".btn-success { background: linear-gradient(135deg, #10B981 0%, #059669 100%); color: white; }";
  html += ".alert { padding: 15px; border-radius: 10px; margin: 20px 0; text-align: center; font-weight: bold; }";
  html += ".alert-warning { background: #FEF3C7; color: #92400E; }";
  html += ".alert-success { background: #D1FAE5; color: #065F46; }";
  html += "</style></head><body>";
  
  html += "<div class='container'>";
  html += "<h1>📡 ESP32 RFID System</h1>";
  html += "<p class='subtitle'>Access Control & Configuration Panel</p>";
  
  html += "<div class='status-box'>";
  html += "<div class='status-item'><span class='label'>Device ID:</span><span class='value'>" + String(DEVICE_ID) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Device Name:</span><span class='value'>" + String(DEVICE_NAME) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Firmware:</span><span class='value'>v" + String(FIRMWARE_VERSION) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Uptime:</span><span class='value'>" + getUptime() + "</span></div>";
  html += "</div>";
  
  html += "<div class='status-box'>";
  html += "<div class='status-item'><span class='label'>Access Point:</span><span class='value status-ok'>Active ✓</span></div>";
  html += "<div class='status-item'><span class='label'>AP SSID:</span><span class='value'>" + String(AP_SSID) + "</span></div>";
  html += "<div class='status-item'><span class='label'>AP IP:</span><span class='value'>" + WiFi.softAPIP().toString() + "</span></div>";
  html += "</div>";
  
  html += "<div class='status-box'>";
  html += "<div class='status-item'><span class='label'>WiFi Status:</span><span class='value ";
  html += wifiConnected ? "status-ok'>Connected ✓" : "status-error'>Disconnected ✗";
  html += "</span></div>";
  
  if (wifiConnected) {
    html += "<div class='status-item'><span class='label'>WiFi SSID:</span><span class='value'>" + WiFi.SSID() + "</span></div>";
    html += "<div class='status-item'><span class='label'>WiFi IP:</span><span class='value'>" + WiFi.localIP().toString() + "</span></div>";
    html += "<div class='status-item'><span class='label'>Signal:</span><span class='value'>" + String(WiFi.RSSI()) + " dBm</span></div>";
  }
  html += "</div>";
  
  html += "<div class='status-box'>";
  html += "<div class='status-item'><span class='label'>RFID Reader:</span><span class='value ";
  html += rfidReaderOK ? "status-ok'>Online ✓" : "status-error'>ERROR ✗";
  html += "</span></div>";
  
  html += "<div class='status-item'><span class='label'>Server:</span><span class='value'>" + serverIP + ":" + String(serverPort) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Server Status:</span><span class='value ";
  html += isServerOnline() ? "status-ok'>Online ✓" : "status-error'>Offline ✗";
  html += "</span></div>";
  html += "</div>";
  
  html += "<div class='status-box'>";
  html += "<div class='status-item'><span class='label'>Total Scans:</span><span class='value'>" + String(totalScans) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Access Granted:</span><span class='value status-ok'>" + String(accessGranted) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Access Denied:</span><span class='value status-error'>" + String(accessDenied) + "</span></div>";
  html += "<div class='status-item'><span class='label'>Mode:</span><span class='value'>" + String(registrationMode ? "Registration" : "Access Check") + "</span></div>";
  html += "</div>";
  
  // System status alert
  if (!rfidReaderOK) {
    html += "<div class='alert alert-warning'>⚠️ RFID Reader Error - Check Wiring!</div>";
  } else if (wifiConnected && isServerOnline()) {
    html += "<div class='alert alert-success'>✅ All Systems Operational</div>";
  } else if (wifiConnected) {
    html += "<div class='alert alert-warning'>⚠️ Configure Django Server</div>";
  } else {
    html += "<div class='alert alert-warning'>⚠️ Configure WiFi Connection</div>";
  }
  
  html += "<button class='btn btn-primary' onclick='location.href=\"/setup\"'>📶 WiFi Setup</button>";
  html += "<button class='btn btn-warning' onclick='location.href=\"/server-setup\"'>🖥️ Server Setup</button>";
  html += "<button class='btn btn-success' onclick='location.reload()'>🔄 Refresh Status</button>";
  
  html += "<p style='text-align:center; color:#9CA3AF; margin-top:20px; font-size:12px;'>";
  html += "ESP32 RFID Access Control System v" + String(FIRMWARE_VERSION);
  html += "</p>";
  
  html += "</div></body></html>";
  
  server.send(200, "text/html", html);
}

void handleSetup() {
  String html = "<!DOCTYPE html><html><head>";
  html += "<meta name='viewport' content='width=device-width, initial-scale=1'>";
  html += "<meta charset='UTF-8'>";
  html += "<title>WiFi Setup</title>";
  html += "<style>";
  html += "* { margin: 0; padding: 0; box-sizing: border-box; }";
  html += "body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; padding: 20px; }";
  html += ".container { max-width: 600px; margin: 0 auto; background: white; padding: 30px; border-radius: 20px; box-shadow: 0 10px 40px rgba(0,0,0,0.3); }";
  html += "h1 { color: #667eea; text-align: center; margin-bottom: 30px; }";
  html += ".form-group { margin: 20px 0; }";
  html += "label { display: block; margin-bottom: 8px; font-weight: bold; color: #374151; }";
  html += "input { width: 100%; padding: 14px; border: 2px solid #E5E7EB; border-radius: 10px; font-size: 16px; }";
  html += "input:focus { outline: none; border-color: #667eea; box-shadow: 0 0 0 3px rgba(102,126,234,0.1); }";
  html += ".btn { width: 100%; padding: 16px; margin: 10px 0; border: none; border-radius: 12px; font-size: 16px; font-weight: bold; cursor: pointer; transition: all 0.3s; }";
  html += ".btn:hover { transform: translateY(-2px); }";
  html += ".btn-scan { background: linear-gradient(135deg, #3B82F6 0%, #2563EB 100%); color: white; }";
  html += ".btn-submit { background: linear-gradient(135deg, #10B981 0%, #059669 100%); color: white; }";
  html += ".btn-back { background: #6B7280; color: white; }";
  html += ".network-list { margin: 15px 0; max-height: 300px; overflow-y: auto; }";
  html += ".network-item { padding: 14px; margin: 8px 0; background: #F3F4F6; border-radius: 10px; cursor: pointer; border: 2px solid transparent; transition: all 0.3s; }";
  html += ".network-item:hover { background: #E5E7EB; border-color: #667eea; transform: translateX(5px); }";
  html += ".hidden { display: none; }";
  html += "#status { padding: 16px; border-radius: 10px; margin: 20px 0; font-weight: bold; text-align: center; }";
  html += ".success { background: #D1FAE5; color: #065F46; }";
  html += ".error { background: #FEE2E2; color: #991B1B; }";
  html += ".info { background: #DBEAFE; color: #1E40AF; }";
  html += "</style></head><body>";
  
  html += "<div class='container'>";
  html += "<h1>📶 WiFi Configuration</h1>";
  html += "<button class='btn btn-scan' onclick='scanNetworks()'>🔍 Scan for Networks</button>";
  html += "<div id='networkList' class='network-list hidden'></div>";
  
  html += "<form id='wifiForm'>";
  html += "<div class='form-group'>";
  html += "<label>Network Name (SSID):</label>";
  html += "<input type='text' id='ssid' required placeholder='Enter WiFi network name'>";
  html += "</div>";
  html += "<div class='form-group'>";
  html += "<label>Password:</label>";
  html += "<input type='password' id='password' placeholder='Leave empty for open networks'>";
  html += "</div>";
  html += "<button type='submit' class='btn btn-submit'>💾 Save & Connect</button>";
  html += "</form>";
  
  html += "<div id='status' class='hidden'></div>";
  html += "<button class='btn btn-back' onclick='location.href=\"/\"'>← Back to Home</button>";
  html += "</div>";
  
  html += "<script>";
  html += "function showStatus(msg, type) {";
  html += "  const statusDiv = document.getElementById('status');";
  html += "  statusDiv.className = type;";
  html += "  statusDiv.textContent = msg;";
  html += "  statusDiv.classList.remove('hidden');";
  html += "}";
  
  html += "async function scanNetworks() {";
  html += "  showStatus('Scanning for networks...', 'info');";
  html += "  try {";
  html += "    const response = await fetch('/scan-wifi');";
  html += "    const data = await response.json();";
  html += "    const listDiv = document.getElementById('networkList');";
  html += "    listDiv.innerHTML = '';";
  html += "    data.networks.forEach(network => {";
  html += "      const div = document.createElement('div');";
  html += "      div.className = 'network-item';";
  html += "      div.innerHTML = '<strong>' + network.ssid + '</strong><br><small>' + network.rssi + ' dBm | ' + network.encryption + '</small>';";
  html += "      div.onclick = () => {";
  html += "        document.getElementById('ssid').value = network.ssid;";
  html += "        showStatus('Selected: ' + network.ssid, 'success');";
  html += "      };";
  html += "      listDiv.appendChild(div);";
  html += "    });";
  html += "    listDiv.classList.remove('hidden');";
  html += "    showStatus('Found ' + data.networks.length + ' networks', 'success');";
  html += "  } catch (error) {";
  html += "    showStatus('Scan failed: ' + error.message, 'error');";
  html += "  }";
  html += "}";
  
  html += "document.getElementById('wifiForm').onsubmit = async (e) => {";
  html += "  e.preventDefault();";
  html += "  const ssid = document.getElementById('ssid').value;";
  html += "  const password = document.getElementById('password').value;";
  html += "  if (!ssid) {";
  html += "    showStatus('Please enter a network name', 'error');";
  html += "    return;";
  html += "  }";
  html += "  showStatus('Connecting to ' + ssid + '...', 'info');";
  html += "  try {";
  html += "    const response = await fetch('/save-wifi', {";
  html += "      method: 'POST',";
  html += "      headers: { 'Content-Type': 'application/json' },";
  html += "      body: JSON.stringify({ ssid: ssid, password: password })";
  html += "    });";
  html += "    const data = await response.json();";
  html += "    if (data.success) {";
  html += "      showStatus('✅ Connected successfully! Redirecting...', 'success');";
  html += "      setTimeout(() => location.href = '/', 3000);";
  html += "    } else {";
  html += "      showStatus('Error: ' + data.message, 'error');";
  html += "    }";
  html += "  } catch (error) {";
  html += "    showStatus('Connection failed: ' + error.message, 'error');";
  html += "  }";
  html += "};";
  html += "</script></body></html>";
  
  server.send(200, "text/html", html);
}

void handleServerSetup() {
  String html = "<!DOCTYPE html><html><head>";
  html += "<meta name='viewport' content='width=device-width, initial-scale=1'>";
  html += "<meta charset='UTF-8'>";
  html += "<title>Server Setup</title>";
  html += "<style>";
  html += "* { margin: 0; padding: 0; box-sizing: border-box; }";
  html += "body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; padding: 20px; }";
  html += ".container { max-width: 600px; margin: 0 auto; background: white; padding: 30px; border-radius: 20px; box-shadow: 0 10px 40px rgba(0,0,0,0.3); }";
  html += "h1 { color: #667eea; text-align: center; margin-bottom: 20px; }";
  html += ".info-box { background: #F3F4F6; padding: 20px; border-radius: 15px; margin: 20px 0; }";
  html += ".info-box h3 { margin-top: 0; color: #374151; }";
  html += ".info-box p { margin: 10px 0; color: #1F2937; }";
  html += ".form-group { margin: 20px 0; }";
  html += "label { display: block; margin-bottom: 8px; font-weight: bold; color: #374151; }";
  html += "input { width: 100%; padding: 14px; border: 2px solid #E5E7EB; border-radius: 10px; font-size: 16px; }";
  html += "input:focus { outline: none; border-color: #667eea; box-shadow: 0 0 0 3px rgba(102,126,234,0.1); }";
  html += ".btn { width: 100%; padding: 16px; margin: 10px 0; border: none; border-radius: 12px; font-size: 16px; font-weight: bold; cursor: pointer; transition: all 0.3s; }";
  html += ".btn:hover { transform: translateY(-2px); }";
  html += ".btn-test { background: linear-gradient(135deg, #3B82F6 0%, #2563EB 100%); color: white; }";
  html += ".btn-submit { background: linear-gradient(135deg, #10B981 0%, #059669 100%); color: white; }";
  html += ".btn-back { background: #6B7280; color: white; }";
  html += ".hidden { display: none; }";
  html += "#status { padding: 16px; border-radius: 10px; margin: 20px 0; font-weight: bold; text-align: center; }";
  html += ".success { background: #D1FAE5; color: #065F46; }";
  html += ".error { background: #FEE2E2; color: #991B1B; }";
  html += ".info { background: #DBEAFE; color: #1E40AF; }";
  html += "ol { margin: 10px 0; padding-left: 20px; }";
  html += "li { margin: 5px 0; }";
  html += "</style></head><body>";
  
  html += "<div class='container'>";
  html += "<h1>🖥️ Server Configuration</h1>";
  
  html += "<div class='info-box'>";
  html += "<h3>Current Server Settings</h3>";
  html += "<p><strong>IP Address:</strong> " + serverIP + "</p>";
  html += "<p><strong>Port:</strong> " + String(serverPort) + "</p>";
  html += "<p><strong>Status:</strong> ";
  html += isServerOnline() ? "<span style='color:#10B981'>🟢 Online</span>" : "<span style='color:#EF4444'>🔴 Offline</span>";
  html += "</p></div>";
  
  html += "<form id='serverForm'>";
  html += "<div class='form-group'>";
  html += "<label>🌐 Django Server IP Address:</label>";
  html += "<input type='text' id='server_ip' value='" + serverIP + "' required placeholder='192.168.1.100'>";
  html += "</div>";
  html += "<div class='form-group'>";
  html += "<label>🔌 Server Port:</label>";
  html += "<input type='number' id='server_port' value='" + String(serverPort) + "' required placeholder='8000'>";
  html += "</div>";
  html += "<button type='button' onclick='testServer()' class='btn btn-test'>🧪 Test Connection</button>";
  html += "<button type='submit' class='btn btn-submit'>💾 Save Configuration</button>";
  html += "</form>";
  
  html += "<div id='status' class='hidden'></div>";
  html += "<button class='btn btn-back' onclick='location.href=\"/\"'>← Back to Home</button>";
  
  html += "<div class='info-box'>";
  html += "<h3>📝 Setup Instructions</h3>";
  html += "<ol>";
  html += "<li>Make sure your Django server is running</li>";
  html += "<li>Server must be on the same network as ESP32</li>";
  html += "<li>Default Django port is 8000</li>";
  html += "<li>Click 'Test' to verify connection</li>";
  html += "<li>Click 'Save' to store configuration</li>";
  html += "</ol></div>";
  
  html += "</div>";
  
  html += "<script>";
  html += "function showStatus(msg, type) {";
  html += "  const statusDiv = document.getElementById('status');";
  html += "  statusDiv.className = type;";
  html += "  statusDiv.textContent = msg;";
  html += "  statusDiv.classList.remove('hidden');";
  html += "}";
  
  html += "async function testServer() {";
  html += "  const ip = document.getElementById('server_ip').value;";
  html += "  const port = document.getElementById('server_port').value;";
  html += "  if (!ip) {";
  html += "    showStatus('Please enter server IP address', 'error');";
  html += "    return;";
  html += "  }";
  html += "  showStatus('Testing connection to ' + ip + ':' + port + '...', 'info');";
  html += "  try {";
  html += "    const response = await fetch('/test-server', {";
  html += "      method: 'POST',";
  html += "      headers: { 'Content-Type': 'application/json' },";
  html += "      body: JSON.stringify({ server_ip: ip, server_port: parseInt(port) })";
  html += "    });";
  html += "    const data = await response.json();";
  html += "    if (data.success) {";
  html += "      showStatus('✅ Server is reachable!', 'success');";
  html += "    } else {";
  html += "      showStatus('❌ ' + data.message, 'error');";
  html += "    }";
  html += "  } catch (error) {";
  html += "    showStatus('❌ Test failed: ' + error.message, 'error');";
  html += "  }";
  html += "}";
  
  html += "document.getElementById('serverForm').onsubmit = async (e) => {";
  html += "  e.preventDefault();";
  html += "  const ip = document.getElementById('server_ip').value;";
  html += "  const port = document.getElementById('server_port').value;";
  html += "  if (!ip) {";
  html += "    showStatus('Please enter server IP address', 'error');";
  html += "    return;";
  html += "  }";
  html += "  showStatus('Saving configuration...', 'info');";
  html += "  try {";
  html += "    const response = await fetch('/save-server', {";
  html += "      method: 'POST',";
  html += "      headers: { 'Content-Type': 'application/json' },";
  html += "      body: JSON.stringify({ server_ip: ip, server_port: parseInt(port) })";
  html += "    });";
  html += "    const data = await response.json();";
  html += "    if (data.success) {";
  html += "      showStatus('✅ Configuration saved! Redirecting...', 'success');";
  html += "      setTimeout(() => location.href = '/', 2000);";
  html += "    } else {";
  html += "      showStatus('Error: ' + data.message, 'error');";
  html += "    }";
  html += "  } catch (error) {";
  html += "    showStatus('Save failed: ' + error.message, 'error');";
  html += "  }";
  html += "};";
  html += "</script></body></html>";
  
  server.send(200, "text/html", html);
}

void handleSaveWiFi() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  
  if (server.method() != HTTP_POST) {
    server.send(405, "application/json", "{\"success\":false,\"message\":\"Method not allowed\"}");
    return;
  }
  
  String body = server.arg("plain");
  StaticJsonDocument<512> doc;
  
  if (deserializeJson(doc, body) != DeserializationError::Ok) {
    server.send(400, "application/json", "{\"success\":false,\"message\":\"Invalid JSON\"}");
    return;
  }
  
  String ssid = doc["ssid"] | "";
  String password = doc["password"] | "";
  
  if (ssid.length() == 0) {
    server.send(400, "application/json", "{\"success\":false,\"message\":\"SSID required\"}");
    return;
  }
  
  saveWiFiCredentials(ssid, password);
  server.send(200, "application/json", "{\"success\":true,\"message\":\"Connecting...\"}");
  
  delay(500);
  WiFi.disconnect();
  delay(500);
  connectToWiFi(ssid, password);
}

void handleSaveServer() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  
  if (server.method() != HTTP_POST) {
    server.send(405, "application/json", "{\"success\":false,\"message\":\"Method not allowed\"}");
    return;
  }
  
  String body = server.arg("plain");
  StaticJsonDocument<256> doc;
  
  if (deserializeJson(doc, body) != DeserializationError::Ok) {
    server.send(400, "application/json", "{\"success\":false,\"message\":\"Invalid JSON\"}");
    return;
  }
  
  String ip = doc["server_ip"] | "";
  int port = doc["server_port"] | 8000;
  
  if (ip.length() == 0) {
    server.send(400, "application/json", "{\"success\":false,\"message\":\"IP address required\"}");
    return;
  }
  
  saveServerConfig(ip, port);
  serverIP = ip;
  serverPort = port;
  
  server.send(200, "application/json", "{\"success\":true,\"message\":\"Server configuration saved\"}");
}

void handleTestServer() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  
  String body = server.arg("plain");
  StaticJsonDocument<256> doc;
  deserializeJson(doc, body);
  
  String testIP = doc["server_ip"] | serverIP;
  int testPort = doc["server_port"] | serverPort;
  
  if (!wifiConnected) {
    server.send(200, "application/json", "{\"success\":false,\"message\":\"WiFi not connected\"}");
    return;
  }
  
  HTTPClient http;
  String url = "http://" + testIP + ":" + String(testPort) + "/api/check-registration-mode/";
  
  http.begin(url);
  http.setTimeout(3000);
  
  int httpCode = http.GET();
  http.end();
  
  if (httpCode > 0) {
    server.send(200, "application/json", "{\"success\":true,\"message\":\"Server is online and reachable\"}");
  } else {
    server.send(200, "application/json", "{\"success\":false,\"message\":\"Server not reachable (check IP, port, and firewall)\"}");
  }
}

void handleScanWiFi() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  
  Serial.println("\n[*] Scanning for WiFi networks...");
  
  int numNetworks = WiFi.scanNetworks();
  
  StaticJsonDocument<2048> doc;
  JsonArray networks = doc.createNestedArray("networks");
  
  Serial.println("[*] Found " + String(numNetworks) + " networks");
  
  for (int i = 0; i < numNetworks && i < 20; i++) {
    JsonObject network = networks.createNestedObject();
    network["ssid"] = WiFi.SSID(i);
    network["rssi"] = WiFi.RSSI(i);
    network["encryption"] = (WiFi.encryptionType(i) == WIFI_AUTH_OPEN) ? "Open" : "Secured";
  }
  
  String response;
  serializeJson(doc, response);
  server.send(200, "application/json", response);
  
  WiFi.scanDelete();
}

void handleStatus() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  
  StaticJsonDocument<1024> doc;
  
  // Device info
  doc["device_id"] = DEVICE_ID;
  doc["device_name"] = DEVICE_NAME;
  doc["firmware_version"] = FIRMWARE_VERSION;
  doc["uptime"] = getUptime();
  
  // Network info
  doc["ap_ssid"] = AP_SSID;
  doc["ap_ip"] = WiFi.softAPIP().toString();
  doc["sta_connected"] = wifiConnected;
  doc["sta_ssid"] = WiFi.SSID();
  doc["sta_ip"] = WiFi.localIP().toString();
  doc["sta_rssi"] = WiFi.RSSI();
  
  // Server info
  doc["server_ip"] = serverIP;
  doc["server_port"] = serverPort;
  doc["server_online"] = isServerOnline();
  
  // System status
  doc["rfid_ok"] = rfidReaderOK;
  doc["registration_mode"] = registrationMode;
  
  // Statistics
  doc["total_scans"] = totalScans;
  doc["access_granted"] = accessGranted;
  doc["access_denied"] = accessDenied;
  
  String response;
  serializeJson(doc, response);
  server.send(200, "application/json", response);
}

// ═══════════════════════════════════════════════════════════════
// UTILITY FUNCTIONS
// ═══════════════════════════════════════════════════════════════

void showDeviceInfo() {
  Serial.println("╔═══════════════════════════════════════════════════════╗");
  Serial.println("║                DEVICE INFORMATION                     ║");
  Serial.println("╠═══════════════════════════════════════════════════════╣");
  Serial.println("║  Device ID:       " + String(DEVICE_ID) + "                            ║");
  Serial.println("║  Device Name:     " + String(DEVICE_NAME) + "               ║");
  Serial.println("║  MAC Address:     " + WiFi.macAddress() + "               ║");
  Serial.println("║  Chip Model:      " + String(ESP.getChipModel()) + "                         ║");
  Serial.println("║  CPU Frequency:   " + String(ESP.getCpuFreqMHz()) + " MHz                          ║");
  Serial.println("║  Flash Size:      " + String(ESP.getFlashChipSize() / 1024 / 1024) + " MB                            ║");
  Serial.println("╚═══════════════════════════════════════════════════════╝\n");
}

void showWiringDiagram() {
  Serial.println("╔═══════════════════════════════════════════════════════╗");
  Serial.println("║            RFID WIRING DIAGRAM                        ║");
  Serial.println("╠═══════════════════════════════════════════════════════╣");
  Serial.println("║  MFRC522 Pin    ESP32 Pin    Wire Color (suggested)  ║");
  Serial.println("║  ──────────────────────────────────────────────────   ║");
  Serial.println("║  RST            GPIO " + String(RST_PIN) + "       Orange                     ║");
  Serial.println("║  SS (SDA)       GPIO " + String(SS_PIN) + "      Yellow                     ║");
  Serial.println("║  MOSI           GPIO " + String(MOSI_PIN) + "      Blue                       ║");
  Serial.println("║  MISO           GPIO " + String(MISO_PIN) + "      Green                      ║");
  Serial.println("║  SCK            GPIO " + String(SCK_PIN) + "      White                      ║");
  Serial.println("║  3.3V           3.3V          Red                        ║");
  Serial.println("║  GND            GND           Black                      ║");
  Serial.println("╠═══════════════════════════════════════════════════════╣");
  Serial.println("║                 IMPORTANT NOTES                       ║");
  Serial.println("║  • Use 3.3V power supply (NOT 5V!)                   ║");
  Serial.println("║  • Check all connections are secure                  ║");
  Serial.println("║  • Module should be less than 15cm from ESP32       ║");
  Serial.println("║  • Avoid loose breadboard connections               ║");
  Serial.println("╚═══════════════════════════════════════════════════════╝\n");
}

String getUptime() {
  unsigned long uptimeSeconds = (millis() - systemStartTime) / 1000;
  
  unsigned long days = uptimeSeconds / 86400;
  unsigned long hours = (uptimeSeconds % 86400) / 3600;
  unsigned long minutes = (uptimeSeconds % 3600) / 60;
  unsigned long seconds = uptimeSeconds % 60;
  
  String uptime = "";
  
  if (days > 0) {
    uptime += String(days) + "d ";
  }
  
  char buffer[20];
  sprintf(buffer, "%02lu:%02lu:%02lu", hours, minutes, seconds);
  uptime += String(buffer);
  
  return uptime;
}

// ═══════════════════════════════════════════════════════════════
// END OF CODE
// ═══════════════════════════════════════════════════════════════