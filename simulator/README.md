# Simulador externo HI-SENS · ESP32-C6

Simula nodos y sensores DS18B20 mediante HTTP; no emula el microcontrolador, BLE ni WiFi. No requiere modificar ni importar el backend de HI-SENS.

## Ejecutar

Desde `MVP-HISENS-V5/simulator/`, con Python 3.10 o posterior:

```sh
pip install fastapi uvicorn httpx
uvicorn sim_server:app --port 8090
```

Abrir http://localhost:8090/. Usar **un solo worker**, sin `--reload`, para evitar emisores duplicados. El servidor escucha en localhost por defecto.

1. Elegir el destino y pulsar **Guardar URL**. Default: `https://hisens.nex-biomedicina.com.ar`; el botón Local selecciona `http://localhost:8000`. Se agrega `/api/v1/telemetry` automáticamente. También admite esa URL completa.
2. Agregar nodos: se crean detenidos con MAC unicast local aleatoria y un DS18B20 con ROM aleatoria de familia `28` y CRC Dallas válido.
3. Editar nombre, MAC, clave completa `identificador.secreto`, intervalo y sensores. **Guardar** aplica los cambios. Una ROM debe ser única entre nodos.
4. Iniciar mediante el switch o **Start All**, o usar **Pulso manual** aun estando detenido. Pulso e inicio guardan primero el formulario. **Stop All** detiene próximos envíos; una solicitud en curso puede finalizar.
5. Abrir una fila de la consola para inspeccionar payload y respuesta. Un HTTP 200 también puede contener `rejected_sequences`; revisar el ACK. Los errores HTTP y de red quedan visibles y no detienen el resto de nodos.

## Modos

| Modo | Comportamiento |
| --- | --- |
| `manual` | Valor fijo entre −55 y 125 °C, con slider e input. |
| `realistic` | Seno suave alrededor del valor base; amplitud y período configurables. |
| `ramp_up` | Sube desde el valor base a la tasa °C/min indicada; se limita a 125 °C. |
| `fault` | Simula el sentinel DS18B20 **−127.0 °C**. El botón −127°C activa y guarda este modo. |

Cambiar modo o parámetros y guardar reinicia la fase de oscilación/rampa. Los valores no-fault se limitan al rango DS18B20. Todos los sensores del nodo se incluyen en **un mismo sample/sequence**.

## Contrato inspeccionado (solo lectura)

Fuentes: `backend/main.py`: `ReadingIn`, `TelemetryBatchRequest`, `get_telemetry_device_or_pending`, `get_current_device`, `ingest`; `esp32/main.cpp`: `TELEMETRY_URL`, `sendPendingTelemetry`.

- Ruta: `POST /api/v1/telemetry`.
- Headers: `Content-Type: application/json`; con clave, **`Authorization: Bearer <api_key>`**. Esta ruta no utiliza `X-API-Key`.
- En el firmware, la URL es `SERVER_URL + /api/v1/telemetry`; el dominio actual del código es un placeholder. Este simulador usa el dominio solicitado arriba.
- Sin clave se omite Authorization: una MAC no activa puede recibir **202 pending** y aparecer en dispositivos pendientes. Una MAC activa sin credencial válida recibe 401. La clave debe obtenerse del flujo existente de autorización de HI-SENS; escribir una clave aleatoria no autoriza el nodo.
- La credencial determina la identidad autenticada; `name` es una etiqueta local. `hardware_id` es `SIM-C6-` seguido de la MAC sin separadores.
- `firmware` y `samples` son obligatorios. `uptime`, `reset_reason`, `mac_address`, `hardware_id`, `rssi` son opcionales en el backend. Cada sample lleva `sequence` BIGINT no negativo, `measured_at` UTC y `readings`.
- Cada reading nuevo usa `sensor_id`, `type: TEMPERATURE`, `value`, `status`. La ruta también admite `rom` legacy. `OK` exige valor finito; los estados de error exigen null.
- Por ello **fault no envía −127 como temperatura válida**: envía `value: null`, `status: SENSOR_DISCONNECTED`, igual que la clasificación del firmware. Esto activa el comportamiento de desconexión, en lugar de una falsa alarma baja.

Ejemplo emitido:

```json
{
  "firmware": "sim-esp32-c6-1.0.0",
  "uptime": 42,
  "reset_reason": "SIMULATOR",
  "mac_address": "02:11:22:33:44:55",
  "hardware_id": "SIM-C6-021122334455",
  "samples": [{
    "sequence": 1796640000000000,
    "measured_at": "2026-12-07T12:00:00Z",
    "readings": [
      {"sensor_id": "2830C3330000005F", "type": "TEMPERATURE", "value": 22.5, "status": "OK"},
      {"sensor_id": "28FF641D921604A3", "type": "TEMPERATURE", "value": null, "status": "SENSOR_DISCONNECTED"}
    ]
  }]
}
```

ACK autenticado: `accepted_sequences`, `duplicate_sequences`, `rejected_sequences`. El simulador muestra la respuesta sin reinterpretarla. Cada pulso reserva y persiste una secuencia nueva **antes** de enviar. No implementa la cola LittleFS ni reintentos de muestras fallidas: el siguiente período genera otra adquisición. El timeout HTTP es 15 s y el intervalo empieza al terminar cada petición; no se solapan envíos del mismo nodo. TLS se valida y no se siguen redirecciones.

## Estado y registros

`sim_state.json` se crea junto al servidor y guarda nodos, sensores, destino, estado `running` y próximo sequence. Escritura mediante archivo temporal, fsync y reemplazo atómico. Un archivo inválido detiene el arranque sin sobrescribirlo. Los nodos que estaban activos vuelven a iniciarse al arrancar el servidor.

Las API keys se guardan en texto claro localmente para poder editarlas; el estado está excluido de Git mediante `simulator/.gitignore`. No publicar ese archivo ni exponer este servidor local (no tiene autenticación). La UI no carga recursos externos.

Los últimos **30 logs** viven solo en RAM y se borran al reiniciar: `timestamp`, `mac`, `payload`, `status_code`, `response`, además de URL e ID. Las claves no se muestran en logs; las respuestas se limitan a 16.000 caracteres. La consola consulta el servidor cada segundo.

## Pruebas sin tráfico real

```sh
python -m unittest discover -s tests -v
```

Usan archivos temporales y `httpx.MockTransport`; no contactan producción ni requieren HI-SENS en ejecución.
