# Dependencia AHTX0 para HI-SENS 0.3.0

Fuente: https://github.com/adafruit/Adafruit_AHTX0/tree/2.0.6 (licencia BSD incluida).

Esta copia de Adafruit AHTX0 2.0.6 agrega un límite de 500 ms por espera del bit
BUSY y devuelve error ante un fallo I2C o un frame ocupado/no calibrado. La versión
original espera indefinidamente cuando el sensor desaparece durante una lectura.
El firmware limita además cada operación Wire a 50 ms.

Dependencias: **Adafruit Unified Sensor** (probada: 1.1.15) y **Adafruit BusIO**
(probada: 1.17.4), además de las
existentes OneWire, DallasTemperature y ArduinoJson 7. Se omite SH110X porque
pertenece a ejemplos con pantalla, no al driver.

Usar esta copia al compilar, no sustituirla por la versión upstream sin timeout.
Con Arduino CLI: agregar `--libraries <repositorio>/esp32/libraries` al comando
`compile --fqbn esp32:esp32:esp32` (Arduino-ESP32 3.3.x), sobre un sketch temporal
con un `.ino` vacío y una copia de `esp32/main.cpp`. En Arduino IDE, instalar esta
carpeta como librería de usuario y mantener las demás dependencias instaladas.

No cargar una imagen de filesystem ni borrar flash/NVS al actualizar el firmware:
se conservan las muestras LittleFS y se acepta tanto `rom` como `sensor_id/type`.
