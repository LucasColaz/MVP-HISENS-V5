// ESP32 DevKit V1: DS18B20 GPIO4 + AHT10 I2C, cola FIFO y HTTPS con ACK.
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiProv.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <LittleFS.h>
#include <Preferences.h>
#include <esp_system.h>
#include <ArduinoJson.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>
#include <Adafruit_AHTX0.h> // Dependencia local con esperas acotadas: libraries/Adafruit_AHTX0.
#include <time.h>
#include <stdio.h>
#include <unistd.h>
#include <math.h>
#include <ctype.h>
#include <array>
#include <vector>
#include <deque>
#include <algorithm>
#include <limits.h>

#define FIRMWARE_VERSION "0.3.0"
// Dominio base del servidor HI-SENS (sin barra final)
#define SERVER_URL "https://hisens.nex-biomedicina.com.ar"
const char* TELEMETRY_URL = SERVER_URL "/api/v1/telemetry";
// Root CAs de Let's Encrypt (ISRG Root X1 + ISRG Root X2) para validar TLS contra hisens.nex-biomedicina.com.ar.
// Nunca se omite la validación TLS (no usar setInsecure()).
static const char ROOT_CA[] PROGMEM = R"EOF(
-----BEGIN CERTIFICATE-----
MIIFazCCA1OgAwIBAgIRAIIQz7DSQONZRGPgu2OCiwAwDQYJKoZIhvcNAQELBQAw
TzELMAkGA1UEBhMCVVMxKTAnBgNVBAoTIEludGVybmV0IFNlY3VyaXR5IFJlc2Vh
cmNoIEdyb3VwMRUwEwYDVQQDEwxJU1JHIFJvb3QgWDEwHhcNMTUwNjA0MTEwNDM4
WhcNMzUwNjA0MTEwNDM4WjBPMQswCQYDVQQGEwJVUzEpMCcGA1UEChMgSW50ZXJu
ZXQgU2VjdXJpdHkgUmVzZWFyY2ggR3JvdXAxFTATBgNVBAMTDElTUkcgUm9vdCBY
MTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBAK3oJHP0FDfzm54rVygc
h77ct984kIxuPOZXoHj3dcKi/vVqbvYATyjb3miGbESTtrFj/RQSa78f0uoxmyF+
0TM8ukj13Xnfs7j/EvEhmkvBioZxaUpmZmyPfjxwv60pIgbz5MDmgK7iS4+3mX6U
A5/TR5d8mUgjU+g4rk8Kb4Mu0UlXjIB0ttov0DiNewNwIRt18jA8+o+u3dpjq+sW
T8KOEUt+zwvo/7V3LvSye0rgTBIlDHCNAymg4VMk7BPZ7hm/ELNKjD+Jo2FR3qyH
B5T0Y3HsLuJvW5iB4YlcNHlsdu87kGJ55tukmi8mxdAQ4Q7e2RCOFvu396j3x+UC
B5iPNgiV5+I3lg02dZ77DnKxHZu8A/lJBdiB3QW0KtZB6awBdpUKD9jf1b0SHzUv
KBds0pjBqAlkd25HN7rOrFleaJ1/ctaJxQZBKT5ZPt0m9STJEadao0xAH0ahmbWn
OlFuhjuefXKnEgV4We0+UXgVCwOPjdAvBbI+e0ocS3MFEvzG6uBQE3xDk3SzynTn
jh8BCNAw1FtxNrQHusEwMFxIt4I7mKZ9YIqioymCzLq9gwQbooMDQaHWBfEbwrbw
qHyGO0aoSCqI3Haadr8faqU9GY/rOPNk3sgrDQoo//fb4hVC1CLQJ13hef4Y53CI
rU7m2Ys6xt0nUW7/vGT1M0NPAgMBAAGjQjBAMA4GA1UdDwEB/wQEAwIBBjAPBgNV
HRMBAf8EBTADAQH/MB0GA1UdDgQWBBR5tFnme7bl5AFzgAiIyBpY9umbbjANBgkq
hkiG9w0BAQsFAAOCAgEAVR9YqbyyqFDQDLHYGmkgJykIrGF1XIpu+ILlaS/V9lZL
ubhzEFnTIZd+50xx+7LSYK05qAvqFyFWhfFQDlnrzuBZ6brJFe+GnY+EgPbk6ZGQ
3BebYhtF8GaV0nxvwuo77x/Py9auJ/GpsMiu/X1+mvoiBOv/2X/qkSsisRcOj/KK
NFtY2PwByVS5uCbMiogziUwthDyC3+6WVwW6LLv3xLfHTjuCvjHIInNzktHCgKQ5
ORAzI4JMPJ+GslWYHb4phowim57iaztXOoJwTdwJx4nLCgdNbOhdjsnvzqvHu7Ur
TkXWStAmzOVyyghqpZXjFaH3pO3JLF+l+/+sKAIuvtd7u+Nxe5AW0wdeRlN8NwdC
jNPElpzVmbUq4JUagEiuTDkHzsxHpFKVK7q4+63SM1N95R1NbdWhscdCb+ZAJzVc
oyi3B43njTOQ5yOf+1CceWxG1bQVs5ZufpsMljq4Ui0/1lvh+wjChP4kqKOJ2qxq
4RgqsahDYVvTH9w7jXbyLeiNdd8XM2w9U/t7y0Ff/9yi0GE44Za4rF2LN9d11TPA
mRGunUHBcnWEvgJBQl9nJEiU0Zsnvgc/ubhPgXRR4Xq37Z0j4r7g1SgEEzwxA57d
emyPxgcYxn/eR44/KJ4EBs+lVDR3veyJm+kXQ99b21/+jh5Xos1AnX5iItreGCc=
-----END CERTIFICATE-----
-----BEGIN CERTIFICATE-----
MIICGzCCAaGgAwIBAgIQQdKd0XLq7qeAwSxs6S+HUjAKBggqhkjOPQQDAzBPMQsw
CQYDVQQGEwJVUzEpMCcGA1UEChMgSW50ZXJuZXQgU2VjdXJpdHkgUmVzZWFyY2gg
R3JvdXAxFTATBgNVBAMTDElTUkcgUm9vdCBYMjAeFw0yMDA5MDQwMDAwMDBaFw00
MDA5MTcxNjAwMDBaME8xCzAJBgNVBAYTAlVTMSkwJwYDVQQKEyBJbnRlcm5ldCBT
ZWN1cml0eSBSZXNlYXJjaCBHcm91cDEVMBMGA1UEAxMMSVNSRyBSb290IFgyMHYw
EAYHKoZIzj0CAQYFK4EEACIDYgAEzZvVn4CDCuwJSvMWSj5cz3es3mcFDR0HttwW
+1qLFNvicWDEukWVEYmO6gbf9yoWHKS5xcUy4APgHoIYOIvXRdgKam7mAHf7AlF9
ItgKbppbd9/w+kHsOdx1ymgHDB/qo0IwQDAOBgNVHQ8BAf8EBAMCAQYwDwYDVR0T
AQH/BAUwAwEB/zAdBgNVHQ4EFgQUfEKWrt5LSDv6kviejM9ti6lyN5UwCgYIKoZI
zj0EAwMDaAAwZQIwe3lORlCEwkSHRhtFcP9Ymd70/aTSVaYgLXTWNLxBo1BfASdW
tL4ndQavEi51mI38AjEAi/V3bNTIZargCyzuFJ0nN6T5U6VR5CmD1/iQMVtCnwr1
/q4AaOeMSQ+2b1tbFfLn
-----END CERTIFICATE-----
)EOF";

constexpr uint8_t ONE_WIRE_PIN = 4;
constexpr uint8_t I2C_SDA_PIN = 21;
constexpr uint8_t I2C_SCL_PIN = 22;
constexpr uint32_t AHT_RETRY_MS = 30000UL;
constexpr uint8_t WIFI_RESET_PIN = 0;
constexpr uint32_t SAMPLE_INTERVAL_MS = 60000UL;
constexpr uint32_t NTP_RETRY_MS = 30000UL;
constexpr uint32_t HTTP_BASE_BACKOFF_MS = 5000UL;
constexpr uint32_t HTTP_MAX_BACKOFF_MS = 300000UL;
constexpr uint32_t WIFI_BACKOFF_MS[] = {5000UL, 15000UL, 30000UL, 60000UL};
constexpr size_t MAX_BATCH_SAMPLES = 30;
constexpr size_t MAX_BATCHES_PER_CYCLE = 2;
constexpr size_t MAX_RAM_SAMPLES = 8;
constexpr size_t MAX_EXPECTED_SENSORS = 2;
constexpr size_t MIN_FREE_FS_BYTES = 16 * 1024;
const char* LOG_FILE = "/telemetry.ndjson";
const char* TEMP_FILE = "/telemetry.tmp";
const char* BACKUP_FILE = "/telemetry.bak";
const char* DEAD_FILE = "/telemetry.dead.ndjson";

Preferences preferences;
String deviceApiKey;
uint32_t bootCounter = 0;
uint32_t sampleCounter = 0;
bool nvsReady = false;
bool sequenceReady = false;
bool sampleCounterExhausted = false;
bool fsMounted = false;
bool queueHealthy = false;
bool filesystemCritical = false;
uint32_t unpersistedSamples = 0;
// TODO PCB final: arrays/ring buffers fijos.
std::deque<String> unsavedSamples;

OneWire oneWire(ONE_WIRE_PIN);
DallasTemperature temperatureSensors(&oneWire);
Adafruit_AHTX0 aht;
bool ahtAvailable = false;
uint32_t nextAhtAttempt = 0;
// Se conservan ROMs ausentes para reportar desconexiones sin reasignar identidades.
std::vector<std::array<uint8_t, 8>> sensorAddress;
bool sensorRomsDirty = false;
bool sensorRomsWritable = true;
char nodeId[32];
char provisioningName[32];
char provisioningPop[16];
volatile bool provisioningActive = false;
volatile bool wifiJustConnected = false;
volatile bool wifiJustDisconnected = false;
volatile uint8_t wifiRetryStep = 0;
uint32_t nextWiFiAttempt = 0;
uint32_t nextSendAttempt = 0;
uint32_t httpBackoffMs = HTTP_BASE_BACKOFF_MS;
uint32_t lastNtpRetry = 0;
uint32_t lastSampleTime = 0;
bool ntpStarted = false;
bool firstSampleTaken = false;

bool due(uint32_t now, uint32_t deadline) {
    return static_cast<int32_t>(now - deadline) >= 0;
}

bool validClock() { return time(nullptr) > 1735689600; }

String timestampUTC(time_t timestamp) {
    struct tm utc;
    char buffer[25];
    if (!gmtime_r(&timestamp, &utc) || !strftime(buffer, sizeof(buffer), "%Y-%m-%dT%H:%M:%SZ", &utc)) return String();
    return String(buffer);
}

bool caConfigured() {
    return strstr(ROOT_CA, "PEGAR_AQUI") == nullptr &&
           strstr(ROOT_CA, "-----BEGIN CERTIFICATE-----") != nullptr &&
           strstr(ROOT_CA, "-----END CERTIFICATE-----") != nullptr;
}

const char* resetReason() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON: return "POWERON";
        case ESP_RST_SW: return "SW";
        case ESP_RST_PANIC: return "PANIC";
        case ESP_RST_INT_WDT:
        case ESP_RST_TASK_WDT:
        case ESP_RST_WDT: return "WDT";
        case ESP_RST_BROWNOUT: return "BROWNOUT";
        default: return "OTHER";
    }
}

void createNodeIdentity() {
    const uint64_t chipId = ESP.getEfuseMac();
    const uint32_t shortId = static_cast<uint32_t>(chipId & 0xFFFFFF);
    snprintf(nodeId, sizeof(nodeId), "ESP32-%06lX", static_cast<unsigned long>(shortId));
    snprintf(provisioningName, sizeof(provisioningName), "TEMP_%06lX", static_cast<unsigned long>(shortId));
    // PoP local del prototipo BLE; no es la credencial de telemetría.
    snprintf(provisioningPop, sizeof(provisioningPop), "P%06lX", static_cast<unsigned long>(shortId));
}

void initSequenceState() {
    nvsReady = preferences.begin("hisens", false);
    if (!nvsReady) {
        Serial.println("[NVS] CRITICO: no se pudo abrir NVS; no se asignaran sequences.");
        return;
    }
    deviceApiKey = preferences.getString("api_key", "");
    const uint32_t previous = preferences.getUInt("boot_counter", 0);
    if (previous == UINT32_MAX) {
        Serial.println("[NVS] CRITICO: boot_counter agotado.");
        return;
    }
    bootCounter = previous + 1;
    // Una escritura por arranque; un resultado dudoso nunca habilita sequences.
    sequenceReady = preferences.putUInt("boot_counter", bootCounter) == sizeof(uint32_t) &&
                    preferences.getUInt("boot_counter", 0) == bootCounter;
    sampleCounter = 0;
    if (!sequenceReady) Serial.println("[NVS] CRITICO: no se pudo persistir boot_counter.");
}

void manageSerialCommands() {
    static char command[256];
    static size_t length = 0;
    static bool overflow = false;
    // Limita el trabajo por iteración; no se imprime ningún contenido recibido.
    for (size_t read = 0; read < 64 && Serial.available(); ++read) {
        const char ch = static_cast<char>(Serial.read());
        if (ch == '\r') continue;
        if (ch != '\n') {
            if (length + 1 < sizeof(command) && ch >= 32 && ch <= 126) command[length++] = ch;
            else overflow = true;
            continue;
        }
        command[length] = '\0';
        if (overflow || !nvsReady) Serial.println("[NVS] Comando rechazado.");
        else if (strcmp(command, "CLEARKEY") == 0) {
            if (!preferences.isKey("api_key") || preferences.remove("api_key")) {
                deviceApiKey = "";
                Serial.println("[NVS] Credencial eliminada; cola conservada.");
            } else Serial.println("[NVS] Error eliminando credencial.");
        } else if (strncmp(command, "SETKEY ", 7) == 0 && length > 7) {
            const char* key = command + 7;
            bool valid = true;
            for (const char* c = key; *c; ++c) if (*c <= 32 || *c >= 127) valid = false;
            if (valid && preferences.putString("api_key", key) == strlen(key)) {
                deviceApiKey = preferences.getString("api_key", "");
                httpBackoffMs = HTTP_BASE_BACKOFF_MS;
                nextSendAttempt = millis();
                Serial.println("[NVS] Credencial guardada.");
            } else Serial.println("[NVS] No se pudo guardar la credencial.");
        } else Serial.println("[SERIAL] Comandos disponibles: SETKEY <key>, CLEARKEY.");
        memset(command, 0, sizeof(command));
        length = 0;
        overflow = false;
    }
}

String addressToString(const uint8_t* address) {
    char text[17];
    for (size_t i = 0; i < 8; ++i) snprintf(text + i * 2, 3, "%02X", address[i]);
    return String(text);
}

void sortSensorAddresses() {
    // El orden solo facilita inspección local; cada reading lleva su ROM completa.
    std::sort(sensorAddress.begin(), sensorAddress.end());
}

void loadSensorAddresses() {
    if (!nvsReady || !preferences.isKey("sensor_roms")) return;
    std::array<uint8_t, 8> stored[MAX_EXPECTED_SENSORS];
    const size_t bytes = preferences.getBytesLength("sensor_roms");
    if (!bytes || bytes > sizeof(stored) || bytes % 8 ||
        preferences.getBytes("sensor_roms", stored, bytes) != bytes) {
        sensorRomsWritable = false;
        Serial.println("[NVS] ROMs ilegibles; se conserva el registro sin sobrescribir.");
        return;
    }
    for (size_t i = 0; i < bytes / 8; ++i) {
        if (stored[i][0] != 0x28 || OneWire::crc8(stored[i].data(), 7) != stored[i][7]) {
            sensorRomsWritable = false;
            Serial.println("[NVS] ROM invalida; se conserva el registro sin sobrescribir.");
            continue;
        }
        if (std::find(sensorAddress.begin(), sensorAddress.end(), stored[i]) == sensorAddress.end())
            sensorAddress.push_back(stored[i]);
    }
}

void discoverTemperatureSensors() {
    temperatureSensors.begin();
    temperatureSensors.setWaitForConversion(true);
    oneWire.reset_search();
    std::array<uint8_t, 8> address;
    while (oneWire.search(address.data())) {
        if (address[0] != 0x28 || OneWire::crc8(address.data(), 7) != address[7]) continue;
        if (std::find(sensorAddress.begin(), sensorAddress.end(), address) == sensorAddress.end()) {
            if (sensorAddress.size() >= MAX_EXPECTED_SENSORS) {
                Serial.println("[TEMP] Limite de dos ROM esperadas; sonda adicional ignorada.");
                continue;
            }
            sensorAddress.push_back(address);
            sensorRomsDirty = true;
            Serial.printf("[TEMP] ROM detectada: %s\n", addressToString(address.data()).c_str());
        }
        //temperatureSensors.setResolution(address.data(), 12);
    }
    oneWire.reset_search();
    sortSensorAddresses();
    if (sensorRomsDirty && nvsReady && sensorRomsWritable) {
        const size_t bytes = sensorAddress.size() * sizeof(sensorAddress[0]);
        if (preferences.putBytes("sensor_roms", sensorAddress.data(), bytes) == bytes)
            sensorRomsDirty = false;
        else Serial.println("[NVS] Error persistiendo ROMs; se reintentara en la proxima adquisicion.");
    }
}

const char* classifyTemperature(float value) {
    if (value == DEVICE_DISCONNECTED_C || value == -127.0f) return "SENSOR_DISCONNECTED";
    if (!isfinite(value) || value < -55.0f || value > 125.0f) return "INVALID_READING";
    // 85 C es válido después de una conversión completa, salvo otra evidencia de error.
    return "OK";
}

bool ahtResponds() {
    Wire.beginTransmission(AHTX0_I2CADDR_DEFAULT);
    return Wire.endTransmission() == 0;
}

void discoverAht() {
    if (ahtAvailable || !due(millis(), nextAhtAttempt)) return;
    // begin() usa la dependencia local con timeout; un AHT averiado no detiene DS18B20.
    ahtAvailable = aht.begin();
    nextAhtAttempt = millis() + AHT_RETRY_MS;
    Serial.println(ahtAvailable ? "[AHT] Sensor disponible." : "[AHT] No disponible; se reintentara.");
}

void addAhtReadings(JsonArray readings) {
    sensors_event_t humidity = {}, temperature = {};
    const char* status = "SENSOR_DISCONNECTED";
    if (ahtResponds()) {
        status = "INVALID_READING";
        if (ahtAvailable && aht.getEvent(&humidity, &temperature) &&
            isfinite(temperature.temperature) && temperature.temperature >= -40.0f && temperature.temperature <= 85.0f &&
            isfinite(humidity.relative_humidity) && humidity.relative_humidity >= 0.0f && humidity.relative_humidity <= 100.0f) {
            status = "OK";
        } else if (!ahtResponds()) {
            status = "SENSOR_DISCONNECTED";
        }
    }
    if (strcmp(status, "OK") != 0 && ahtAvailable) {
        ahtAvailable = false;
        nextAhtAttempt = millis() + AHT_RETRY_MS;
    }
    // Ambos canales pertenecen a la misma adquisición y fallan juntos.
    for (size_t channel = 0; channel < 2; ++channel) {
        JsonObject reading = readings.add<JsonObject>();
        reading["sensor_id"] = channel == 0 ? "AHT10-01-TEMP" : "AHT10-01-HUM";
        reading["type"] = channel == 0 ? "TEMPERATURE" : "HUMIDITY";
        reading["status"] = status;
        reading["value"] = nullptr;
        if (strcmp(status, "OK") == 0) {
            const float value = channel == 0 ? temperature.temperature : humidity.relative_humidity;
            reading["value"] = roundf(value * 100.0f) / 100.0f;
        }
    }
}

String filesystemPath(const char* relative) { return String("/littlefs") + relative; }

bool syncAndClose(FILE* file) {
    // File.flush()/close() de Arduino devuelven void. POSIX expone los errores reales.
    bool ok = fflush(file) == 0;
    if (fsync(fileno(file)) != 0) ok = false;
    if (ferror(file)) ok = false;
    if (fclose(file) != 0) ok = false;
    return ok;
}

size_t fileSize(const char* path) {
    File file = LittleFS.open(path, FILE_READ);
    if (!file) return 0;
    const size_t result = file.size();
    file.close();
    return result;
}

bool enoughFilesystemSpace(size_t additionalBytes) {
    const size_t total = LittleFS.totalBytes(), used = LittleFS.usedBytes();
    const size_t freeBytes = total >= used ? total - used : 0;
    // Reserva espacio para copiar la cola en TEMP sin borrar datos pendientes.
    const bool enough = freeBytes >= MIN_FREE_FS_BYTES + fileSize(LOG_FILE) + 2 * additionalBytes;
    if (!enough && !filesystemCritical) Serial.println("[FS] CRITICO: espacio insuficiente; no se borran muestras pendientes.");
    filesystemCritical = !enough;
    return enough;
}

bool appendLineChecked(const char* path, const String& line, bool reserveRewrite = true) {
    if (!fsMounted || !queueHealthy) return false;
    if (reserveRewrite && !enoughFilesystemSpace(line.length() + 2)) return false;
    const String fullPath = filesystemPath(path);
    FILE* file = fopen(fullPath.c_str(), "ab+");
    if (!file) return false;
    bool ok = fseek(file, 0, SEEK_END) == 0;
    long end = ok ? ftell(file) : -1;
    if (end < 0) ok = false;
    // Un append interrumpido nunca se concatena con la siguiente adquisición.
    if (ok && end > 0) {
        ok = fseek(file, -1, SEEK_END) == 0;
        const int last = ok ? fgetc(file) : EOF;
        if (last == EOF || fseek(file, 0, SEEK_END) != 0) ok = false;
        if (ok && last != '\n' && fputc('\n', file) == EOF) ok = false;
    }
    if (ok && fwrite(line.c_str(), 1, line.length(), file) != line.length()) ok = false;
    if (ok && fputc('\n', file) == EOF) ok = false;
    return syncAndClose(file) && ok;
}

bool isFileSuffix(const char* suffixPath, const char* originalPath) {
    File suffix = LittleFS.open(suffixPath, FILE_READ);
    File original = LittleFS.open(originalPath, FILE_READ);
    if (!suffix || !original || suffix.size() > original.size()) return false;
    if (!original.seek(original.size() - suffix.size())) return false;
    bool same = true;
    while (suffix.available()) {
        const int left = suffix.read(), right = original.read();
        if (left < 0 || right < 0 || left != right) { same = false; break; }
    }
    suffix.close();
    original.close();
    return same;
}

bool recoverLogIfNecessary() {
    queueHealthy = false;
    // BACKUP es la cola anterior completa. Volver a ella solo puede repetir ACKs.
    if (LittleFS.exists(BACKUP_FILE)) {
        if (LittleFS.exists(LOG_FILE)) {
            if (!isFileSuffix(LOG_FILE, BACKUP_FILE)) {
                Serial.println("[FS] CRITICO: LOG/BACKUP ambiguos; se conservan ambos sin modificar.");
                return false;
            }
            if (!LittleFS.remove(LOG_FILE)) return false;
        }
        if (!LittleFS.rename(BACKUP_FILE, LOG_FILE)) return false;
    }
    if (LittleFS.exists(TEMP_FILE)) {
        if (!LittleFS.exists(LOG_FILE)) {
            // Sin original ni backup, TEMP es la única copia: conservarla como cola.
            if (!LittleFS.rename(TEMP_FILE, LOG_FILE)) return false;
        } else {
            // Antes de LOG->BACKUP, TEMP es solo una copia (quizá parcial) de LOG.
            if (!LittleFS.remove(TEMP_FILE)) return false;
        }
    }
    queueHealthy = true;
    return true;
}

bool removePrefixBytes(size_t bytes) {
    // TODO PCB final: head-offset/checkpoint + compactación periódica.
    if (!bytes) return true;
    if (!queueHealthy || LittleFS.exists(BACKUP_FILE) || LittleFS.exists(TEMP_FILE)) return false;
    File input = LittleFS.open(LOG_FILE, FILE_READ);
    if (!input || bytes > input.size() || !input.seek(bytes)) return false;
    const size_t expected = input.size() - bytes;
    FILE* output = fopen(filesystemPath(TEMP_FILE).c_str(), "wb");
    if (!output) { input.close(); return false; }
    uint8_t buffer[512];
    size_t copied = 0;
    bool ok = true;
    while (copied < expected) {
        const size_t wanted = std::min(sizeof(buffer), expected - copied);
        const size_t count = input.read(buffer, wanted);
        if (count != wanted || fwrite(buffer, 1, count, output) != count) { ok = false; break; }
        copied += count;
        yield();
    }
    input.close();
    ok = syncAndClose(output) && ok && copied == expected;
    if (!ok || !isFileSuffix(TEMP_FILE, LOG_FILE)) {
        queueHealthy = false;
        recoverLogIfNecessary();
        return false;
    }
    queueHealthy = false; // No se agregan muestras mientras existan marcadores de transacción.
    if (!LittleFS.rename(LOG_FILE, BACKUP_FILE) || !LittleFS.rename(TEMP_FILE, LOG_FILE)) {
        recoverLogIfNecessary();
        return false;
    }
    if (!LittleFS.remove(BACKUP_FILE)) {
        recoverLogIfNecessary();
        return false;
    }
    queueHealthy = true;
    filesystemCritical = false;
    return true;
}

bool saveSample(const JsonDocument& sample) {
    String line;
    const size_t expected = measureJson(sample);
    if (!line.reserve(expected + 1) || serializeJson(sample, line) != expected || sample.overflowed()) return false;
    return appendLineChecked(LOG_FILE, line);
}

void takeTemperatureSample() {
    discoverTemperatureSensors();
    temperatureSensors.requestTemperatures(); // Conversión DS18B20 a 12 bits: hasta 750 ms.
    JsonDocument sample;
    const bool canAllocate = sequenceReady && !sampleCounterExhausted;
    const uint64_t sequence = (uint64_t(bootCounter) << 32) | sampleCounter;
    if (canAllocate) {
        if (sampleCounter == UINT32_MAX) sampleCounterExhausted = true;
        sampleCounter++;
    }
    sample["sequence"] = sequence;
    sample["measured_at"] = nullptr;
    if (validClock()) sample["measured_at"] = timestampUTC(time(nullptr));
    JsonArray readings = sample["readings"].to<JsonArray>();
for (const auto& address : sensorAddress) {

    const float value =
        temperatureSensors.getTempC(address.data());

    const char* status =
        classifyTemperature(value);

    Serial.printf(
        "[TEMP] ROM=%s raw=%.2f status=%s\n",
        addressToString(address.data()).c_str(),
        value,
        status
    );

    JsonObject reading =
        readings.add<JsonObject>();

    reading["sensor_id"] =
        addressToString(address.data());
    reading["type"] = "TEMPERATURE";

    reading["status"] =
        status;

    reading["value"] =
        nullptr;

    if (strcmp(status, "OK") == 0) {
        reading["value"] =
            roundf(value * 100.0f) / 100.0f;
    }
}
    addAhtReadings(readings);
    if (!canAllocate || sample.overflowed()) {
        ++unpersistedSamples;
        Serial.printf("[SAMPLE] CRITICO: adquisicion sin persistir; total=%lu (NVS/memoria).\n", static_cast<unsigned long>(unpersistedSamples));
        return;
    }
    if (unsavedSamples.empty() && saveSample(sample)) {
        Serial.printf("[FS] Sequence %llu persistida; readings=%u.\n", static_cast<unsigned long long>(sequence), static_cast<unsigned>(readings.size()));
        return;
    }
    String line;
    const size_t expected = measureJson(sample);
    if (unsavedSamples.size() < MAX_RAM_SAMPLES && line.reserve(expected + 1) && serializeJson(sample, line) == expected) {
        unsavedSamples.push_back(std::move(line));
        Serial.printf("[FS] CRITICO: sequence %llu solo en RAM; pendiente de persistir.\n", static_cast<unsigned long long>(sequence));
    } else {
        ++unpersistedSamples;
        Serial.printf("[FS] CRITICO: sin capacidad para sequence %llu; muestras no persistidas=%lu.\n", static_cast<unsigned long long>(sequence), static_cast<unsigned long>(unpersistedSamples));
    }
}

bool validStoredSample(JsonDocument& sample) {
    if (!sample.is<JsonObject>() || !sample["sequence"].is<uint64_t>() ||
        sample["measured_at"].isUnbound() ||
        (!sample["measured_at"].isNull() && !sample["measured_at"].is<const char*>()) ||
        !sample["readings"].is<JsonArray>()) return false;
    for (JsonObject reading : sample["readings"].as<JsonArray>()) {
        const char* status = reading["status"] | "";
        if (reading["sensor_id"].isUnbound()) {
            // 0.2.0: se envía intacta, con el mismo sequence, sin migrar el FIFO.
            const char* rom = reading["rom"] | "";
            if (strlen(rom) != 16) return false;
            for (const char* c = rom; *c; ++c) if (!isxdigit(static_cast<unsigned char>(*c))) return false;
        } else {
            const char* sensorId = reading["sensor_id"] | "";
            const char* type = reading["type"] | "";
            if (!strlen(sensorId) || strlen(sensorId) > 128) return false;
            for (const char* c = sensorId; *c; ++c)
                if (!isalnum(static_cast<unsigned char>(*c)) && *c != '-' && *c != '_' && *c != '.') return false;
            bool validType = false;
            for (const char* allowed : {"TEMPERATURE", "HUMIDITY", "PRESSURE", "DIFFERENTIAL_PRESSURE", "AIR_QUALITY", "CONTACT"})
                if (strcmp(type, allowed) == 0) validType = true;
            if (!validType) return false;
        }
        if (strcmp(status, "OK") == 0) {
            if (!reading["value"].is<float>() || !isfinite(reading["value"].as<float>())) return false;
        } else if (strcmp(status, "SENSOR_DISCONNECTED") == 0 || strcmp(status, "INVALID_READING") == 0) {
            if (reading["value"].isUnbound() || !reading["value"].isNull()) return false;
        } else return false;
    }
    return true;
}

bool deadLetterPrefix(size_t bytes) {
    File input = LittleFS.open(LOG_FILE, FILE_READ);
    if (!input || bytes > input.size()) return false;
    FILE* output = fopen(filesystemPath(DEAD_FILE).c_str(), "ab+");
    if (!output) { input.close(); return false; }
    bool ok = fseek(output, 0, SEEK_END) == 0;
    const long end = ok ? ftell(output) : -1;
    if (end < 0) ok = false;
    if (ok && end > 0) {
        ok = fseek(output, -1, SEEK_END) == 0;
        const int last = ok ? fgetc(output) : EOF;
        if (last == EOF || fseek(output, 0, SEEK_END) != 0) ok = false;
        if (ok && last != '\n' && fputc('\n', output) == EOF) ok = false;
    }
    uint8_t buffer[512];
    size_t copied = 0;
    int lastByte = -1;
    while (ok && copied < bytes) {
        const size_t wanted = std::min(sizeof(buffer), bytes - copied);
        const size_t count = input.read(buffer, wanted);
        if (count != wanted || fwrite(buffer, 1, count, output) != count) { ok = false; break; }
        lastByte = buffer[count - 1];
        copied += count;
        yield();
    }
    if (ok && lastByte != '\n' && fputc('\n', output) == EOF) ok = false;
    input.close();
    // Copia exacta por bytes, incluso si la línea corrupta no cabía en un String.
    return syncAndClose(output) && ok && copied == bytes;
}

bool buildBatch(JsonDocument& batchDoc) {
    batchDoc.clear();
    batchDoc["firmware"] = FIRMWARE_VERSION;
    uint32_t uptimeSeconds = millis() / 1000UL;
    batchDoc["uptime"] = uptimeSeconds;
    batchDoc["reset_reason"] = resetReason();
    JsonArray samples = batchDoc["samples"].to<JsonArray>();
    // Se tratan como máximo 30 líneas corruptas por vuelta para no monopolizar loop.
    for (size_t quarantined = 0; quarantined < MAX_BATCH_SAMPLES; ++quarantined) {
        File input = LittleFS.open(LOG_FILE, FILE_READ);
        if (!input) return false;
        while (input.available() && samples.size() < MAX_BATCH_SAMPLES) {
            const size_t start = input.position();
            String line = input.readStringUntil('\n');
            const size_t consumed = input.position() - start;
            const bool complete = consumed == line.length() + 1;
            JsonDocument sample;
            const bool valid = complete && !deserializeJson(sample, line) && validStoredSample(sample);
            if (!valid) {
                input.close();
                if (samples.size()) return !batchDoc.overflowed();
                // Copia durable antes de retirar una línea corrupta del FIFO.
                if (!deadLetterPrefix(consumed) || !removePrefixBytes(consumed)) return false;
                Serial.println("[FS] Linea local invalida preservada en dead-letter.");
                break;
            }
            if (!samples.add(sample.as<JsonObjectConst>()) || batchDoc.overflowed()) { input.close(); return false; }
        }
        if (input) input.close();
        if (samples.size()) return !batchDoc.overflowed();
        if (!fileSize(LOG_FILE)) return false;
    }
    return false;
}

bool sequenceIn(JsonArrayConst values, uint64_t sequence) {
    for (JsonVariantConst value : values) if (value.as<uint64_t>() == sequence) return true;
    return false;
}

bool validAck(JsonDocument& ack, JsonArrayConst sent) {
    if (!ack.is<JsonObject>() || ack.overflowed()) return false;
    const bool normalAck = ack["accepted_sequences"].is<JsonArray>() && ack["duplicate_sequences"].is<JsonArray>();
    if (!normalAck && !ack["rejected_sequences"].is<JsonArray>()) return false;
    for (const char* field : {"accepted_sequences", "duplicate_sequences"}) {
        if (!ack[field].isUnbound() && !ack[field].is<JsonArray>()) return false;
        for (JsonVariantConst item : ack[field].as<JsonArrayConst>()) {
            if (!item.is<uint64_t>()) return false;
            bool found = false;
            for (JsonObjectConst sample : sent) if (sample["sequence"].as<uint64_t>() == item.as<uint64_t>()) found = true;
            if (!found) return false;
        }
    }
    if (!ack["rejected_sequences"].isUnbound() && !ack["rejected_sequences"].is<JsonArray>()) return false;
    for (JsonVariantConst item : ack["rejected_sequences"].as<JsonArrayConst>()) {
        if (!item.is<JsonObject>() || !item["sequence"].is<uint64_t>() ||
            (!item["reason"].isUnbound() && !item["reason"].is<const char*>())) return false;
        const uint64_t sequence = item["sequence"].as<uint64_t>();
        bool found = false;
        for (JsonObjectConst sample : sent) if (sample["sequence"].as<uint64_t>() == sequence) found = true;
        if (!found || sequenceIn(ack["accepted_sequences"].as<JsonArrayConst>(), sequence) ||
            sequenceIn(ack["duplicate_sequences"].as<JsonArrayConst>(), sequence)) return false;
    }
    return true;
}

JsonObjectConst rejectedSequence(JsonDocument& ack, uint64_t sequence) {
    for (JsonObjectConst item : ack["rejected_sequences"].as<JsonArrayConst>())
        if (item["sequence"].as<uint64_t>() == sequence) return item;
    return JsonObjectConst();
}

bool deadLetterRejected(const String& original, uint64_t sequence, const char* reason) {
    // La linea original queda intacta; la siguiente documenta el rechazo del backend.
    JsonDocument metadata;
    metadata["sequence"] = sequence;
    metadata["reason"] = reason;
    metadata["dead_letter"] = "BACKEND_REJECTED";
    String record;
    const size_t expected = original.length() + 1 + measureJson(metadata);
    if (metadata.overflowed() || !record.reserve(expected + 1)) return false;
    record = original;
    record += '\n';
    if (serializeJson(metadata, record) != measureJson(metadata) || record.length() != expected) return false;
    return appendLineChecked(DEAD_FILE, record);
}

bool removeConfirmedPrefix(JsonDocument& ack, JsonArrayConst sent, size_t& confirmed) {
    confirmed = 0;
    File input = LittleFS.open(LOG_FILE, FILE_READ);
    if (!input) return false;
    size_t bytes = 0;
    for (JsonObjectConst expected : sent) {
        const uint64_t sequence = expected["sequence"].as<uint64_t>();
        const JsonObjectConst rejected = rejectedSequence(ack, sequence);
        if (!sequenceIn(ack["accepted_sequences"].as<JsonArrayConst>(), sequence) &&
            !sequenceIn(ack["duplicate_sequences"].as<JsonArrayConst>(), sequence) && rejected.isNull()) break;
        if (!input.available()) { input.close(); return false; }
        const size_t before = input.position();
        String line = input.readStringUntil('\n');
        JsonDocument sample;
        if (input.position() - before != line.length() + 1 || deserializeJson(sample, line) ||
            !validStoredSample(sample) || sample["sequence"].as<uint64_t>() != sequence) {
            input.close(); return false;
        }
        if (!rejected.isNull() && !deadLetterRejected(line, sequence, rejected["reason"] | "BACKEND_REJECTED")) {
            input.close(); return false;
        }
        bytes = input.position();
        ++confirmed;
    }
    input.close();
    return removePrefixBytes(bytes);
}

void scheduleHttpRetry(bool unauthorized = false) {
    const uint32_t wait = unauthorized ? HTTP_MAX_BACKOFF_MS : httpBackoffMs;
    nextSendAttempt = millis() + wait + esp_random() % 1000;
    httpBackoffMs = std::min(HTTP_MAX_BACKOFF_MS, httpBackoffMs * 2);
}

bool sendPendingTelemetry() {
    if (!fsMounted || !queueHealthy || deviceApiKey.isEmpty() || !caConfigured() ||
        WiFi.status() != WL_CONNECTED || !validClock()) return false;
    JsonDocument batch;
    if (!buildBatch(batch)) {
        nextSendAttempt = millis() + HTTP_BASE_BACKOFF_MS;
        return false;
    }
    String payload;
    const size_t expected = measureJson(batch);
    if (!payload.reserve(expected + 1) || serializeJson(batch, payload) != expected) { scheduleHttpRetry(); return false; }
    WiFiClientSecure client;
    client.setCACert(ROOT_CA);
    client.setHandshakeTimeout(10);
    HTTPClient http;
    http.setConnectTimeout(5000);
    http.setTimeout(10000);
    if (!http.begin(client, TELEMETRY_URL)) { scheduleHttpRetry(); return false; }
    http.addHeader("Content-Type", "application/json");
    http.addHeader("Authorization", "Bearer " + deviceApiKey);
    const int httpCode = http.POST(payload);
    const String response = httpCode > 0 ? http.getString() : String();
    http.end();
    Serial.printf("[HTTP] status=%d samples=%u response_bytes=%u\n", httpCode,
                  static_cast<unsigned>(batch["samples"].size()), static_cast<unsigned>(response.length()));
    const bool success = httpCode >= 200 && httpCode < 300;
    const bool contractError = httpCode == 400 || httpCode == 409 || httpCode == 422;
    if (success || contractError) {
        JsonDocument ack;
        if (deserializeJson(ack, response) || !validAck(ack, batch["samples"].as<JsonArrayConst>()) ||
            (contractError && ack["rejected_sequences"].size() == 0)) {
            Serial.println("[HTTP] ACK invalido; FIFO conservado.");
            scheduleHttpRetry();
            return false;
        }
        if (contractError) {
            // Un HTTP de error solo permite resolver rechazos permanentes explicitos.
            ack.remove("accepted_sequences");
            ack.remove("duplicate_sequences");
        }
        httpBackoffMs = HTTP_BASE_BACKOFF_MS;
        size_t confirmed = 0;
        if (!removeConfirmedPrefix(ack, batch["samples"].as<JsonArrayConst>(), confirmed)) {
            scheduleHttpRetry(); return false;
        }
        nextSendAttempt = millis() + (confirmed ? 0 : HTTP_BASE_BACKOFF_MS + esp_random() % 1000);
        Serial.printf("[HTTP] Prefijo resuelto: %u adquisiciones.\n", static_cast<unsigned>(confirmed));
        return confirmed > 0;
    }
    if (httpCode == 401 || httpCode == 403) {
        Serial.println("[HTTP] Credencial no autorizada; FIFO conservado y espera larga.");
    }
    scheduleHttpRetry(httpCode == 401 || httpCode == 403);
    return false;
}

void sysProvEvent(arduino_event_t* event) {
    switch (event->event_id) {
        case ARDUINO_EVENT_PROV_INIT: WiFiProv.disableAutoStop(10000); break;
        case ARDUINO_EVENT_PROV_START:
            provisioningActive = true;
            Serial.printf("[BLE] Provisioning iniciado: %s\n", provisioningName);
            break;
        case ARDUINO_EVENT_PROV_CRED_RECV: Serial.println("[BLE] Credenciales recibidas."); break;
        case ARDUINO_EVENT_PROV_CRED_SUCCESS: WiFiProv.endProvision(); break;
        case ARDUINO_EVENT_PROV_CRED_FAIL: Serial.println("[BLE] Credenciales rechazadas."); break;
        case ARDUINO_EVENT_PROV_END: provisioningActive = false; break;
        case ARDUINO_EVENT_WIFI_STA_GOT_IP:
            wifiRetryStep = 0;
            wifiJustConnected = true;
            break;
        case ARDUINO_EVENT_WIFI_STA_DISCONNECTED: wifiJustDisconnected = true; break;
        default: break;
    }
}

void manageWiFi() {
    const uint32_t now = millis();
    if (wifiJustConnected) {
        wifiJustConnected = false;
        wifiJustDisconnected = false;
        wifiRetryStep = 0;
        nextSendAttempt = now;
        ntpStarted = false;
        Serial.println("[WiFi] Conexion establecida.");
    }
    if (wifiJustDisconnected) {
        wifiJustDisconnected = false;
        nextWiFiAttempt = now + WIFI_BACKOFF_MS[wifiRetryStep] + esp_random() % 1000;
    }
    if (WiFi.status() == WL_CONNECTED || provisioningActive || !due(now, nextWiFiAttempt)) return;
    WiFi.reconnect();
    if (wifiRetryStep < 3) wifiRetryStep = static_cast<uint8_t>(wifiRetryStep + 1);
    nextWiFiAttempt = now + WIFI_BACKOFF_MS[wifiRetryStep] + esp_random() % 1000;
}

void manageWiFiResetButton() {
    static uint32_t pressedAt = 0;
    static bool held = false, done = false;
    if (digitalRead(WIFI_RESET_PIN) == LOW) {
        if (!held) { held = true; pressedAt = millis(); }
        if (!done && uint32_t(millis() - pressedAt) >= 5000UL) {
            done = true;
            Serial.println("[WiFi] Reinicio solicitado para borrar credenciales WiFi.");
            WiFi.disconnect(true, true);
            ESP.restart();
        }
    } else { held = false; done = false; }
}

void manageNTP() {
    static bool clockWasValid = false;
    const uint32_t now = millis();
    if (validClock()) {
        if (!clockWasValid) nextSendAttempt = now;
        clockWasValid = true;
        return;
    }
    clockWasValid = false;
    if (WiFi.status() != WL_CONNECTED) return;
    if (!ntpStarted || uint32_t(now - lastNtpRetry) >= NTP_RETRY_MS) {
        ntpStarted = true;
        lastNtpRetry = now;
        configTime(0, 0, "pool.ntp.org", "time.google.com", "time.cloudflare.com");
    }
}

void manageSampling() {
    static uint32_t lastFsRetry = 0;
    const uint32_t now = millis();
    if (uint32_t(now - lastFsRetry) >= 5000UL) {
        lastFsRetry = now;
        if (!fsMounted) fsMounted = LittleFS.begin(false);
        if (fsMounted && !queueHealthy) recoverLogIfNecessary();
        if (!unsavedSamples.empty() && appendLineChecked(LOG_FILE, unsavedSamples.front())) unsavedSamples.pop_front();
    }
    if (!firstSampleTaken || uint32_t(now - lastSampleTime) >= SAMPLE_INTERVAL_MS) {
        firstSampleTaken = true;
        lastSampleTime = now;
        takeTemperatureSample();
    }
}

void manageTelemetryUpload() {
    if (!fsMounted || !queueHealthy || deviceApiKey.isEmpty() || !caConfigured() ||
        WiFi.status() != WL_CONNECTED || !validClock() || !due(millis(), nextSendAttempt)) return;
    for (size_t i = 0; i < MAX_BATCHES_PER_CYCLE; ++i) {
        if (!sendPendingTelemetry()) return;
        delay(1);
        if (uint32_t(millis() - lastSampleTime) >= SAMPLE_INTERVAL_MS) break;
    }
    nextSendAttempt = millis() + 1000UL;
}

void setup() {
    Serial.begin(115200);
    delay(1000);

    Serial.println();
    Serial.println("========== INICIO ==========");

    Serial.println("[DEBUG] 1 - createNodeIdentity()");
    createNodeIdentity();

    Serial.println("[DEBUG] 2 - initSequenceState()");
    initSequenceState();

    Serial.println("[DEBUG] 3 - loadSensorAddresses()");
    loadSensorAddresses();

    Serial.println("[DEBUG] 4 - LittleFS.begin()");
    fsMounted = LittleFS.begin(false);

    if (fsMounted) {
        Serial.println("[DEBUG] LittleFS OK");

        Serial.println("[DEBUG] 5 - recoverLogIfNecessary()");
        recoverLogIfNecessary();

        Serial.println("[DEBUG] recoverLogIfNecessary OK");
    } else {
        Serial.println("[FS] CRITICO: montaje fallido.");
    }

    Serial.println("[DEBUG] 6 - discoverTemperatureSensors()");
    discoverTemperatureSensors();
    Serial.println("[DEBUG] discoverTemperatureSensors OK");

    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
    Wire.setTimeOut(50);
    discoverAht();

    Serial.println("[DEBUG] 7 - configurando boton");
    pinMode(WIFI_RESET_PIN, INPUT_PULLUP);

    Serial.println("[DEBUG] 8 - WiFi.onEvent()");
    WiFi.onEvent(sysProvEvent);
    Serial.println("[DEBUG] WiFi.onEvent OK");

    Serial.println("[DEBUG] 9 - WiFi.mode()");
    WiFi.mode(WIFI_STA);
    Serial.println("[DEBUG] WiFi.mode OK");

    Serial.println("[DEBUG] 10 - WiFi.setSleep(false)");
    WiFi.setSleep(false);

    Serial.println("[DEBUG] 11 - WiFi.setAutoReconnect()");
    WiFi.setAutoReconnect(true);

    Serial.println("[DEBUG] 12 - WiFi.persistent()");
    WiFi.persistent(true);

    nextWiFiAttempt =
        millis() +
        WIFI_BACKOFF_MS[0] +
        esp_random() % 1000;

    Serial.println("[DEBUG] 13 - WiFiProv.initProvision()");

    WiFiProv.initProvision(
        NETWORK_PROV_SCHEME_BLE,
        NETWORK_PROV_SCHEME_HANDLER_FREE_BTDM
    );

    Serial.println("[DEBUG] WiFiProv.initProvision OK");

    Serial.println("[DEBUG] 14 - WiFiProv.beginProvision()");

    WiFiProv.beginProvision(
        NETWORK_PROV_SCHEME_BLE,
        NETWORK_PROV_SCHEME_HANDLER_FREE_BTDM,
        NETWORK_PROV_SECURITY_1,
        provisioningPop,
        provisioningName
    );

    Serial.println("[DEBUG] WiFiProv.beginProvision OK");

    Serial.printf(
        "[SYS] node=%s firmware=%s\n",
        nodeId,
        FIRMWARE_VERSION
    );

    Serial.printf(
        "[BLE] Nombre esperado: %s\n",
        provisioningName
    );

    Serial.printf(
        "[BLE] PoP esperado: %s\n",
        provisioningPop
    );

    if (!caConfigured()) {
        Serial.println(
            "[HTTPS] CA pendiente de configurar; solo almacenamiento local."
        );
    }

    if (deviceApiKey.isEmpty()) {
        Serial.println(
            "[NVS] Falta API key; provisionar mediante SETKEY."
        );
    }

    Serial.println("[DEBUG] 15 - manageSampling()");
    manageSampling();

    Serial.println("[DEBUG] SETUP COMPLETO");
}

void loop() {
    manageSerialCommands();
    manageWiFiResetButton();
    manageWiFi();
    manageNTP();
    discoverAht();
    manageSampling();
    manageTelemetryUpload();
    delay(1);
}
