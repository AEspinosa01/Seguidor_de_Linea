# Seguidor de Línea PID — Raspberry Pi 5 + ESP32-S3

Robot seguidor de línea con control PID, memoria de bifurcaciones, sensor de color y panel web de ajuste en vivo. El trabajo se reparte entre dos placas:

- **Raspberry Pi 5 (cerebro)**: [`RaspberryPi5/cerebro.py`](RaspberryPi5/cerebro.py) toma **todas** las decisiones (PID, giros en intersecciones, clasificación de color, LED de estado) y sirve el dashboard web.
- **ESP32-S3 (esclavo)**: [`ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino`](ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino) lee los sensores, se los envía a la Pi y aplica a los motores y LEDs lo que la Pi ordena. Solo conserva comportamiento de seguridad.

Las dos placas se comunican por **UART a 460800 baudios** con un protocolo de texto con checksum.

> La versión autónoma original (todo en el ESP32, con Wi-Fi propio) sigue en [`ESP32_S3/`](ESP32_S3/) como respaldo.
> La documentación técnica completa de esta versión está en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).

---

## Características

- **PID a 100 Hz**: el ESP32 envía los 7 sensores IR cada 10 ms y la Pi responde con las velocidades de los motores.
- **Bifurcaciones con memoria**: los sensores exteriores analógicos recuerdan hacia qué lado girar en la próxima intersección.
- **Giro no bloqueante**: la maniobra en la intersección es una máquina de estados; el dashboard y el botón PARAR funcionan durante el giro.
- **Sensor de color TCS34725**: clasificación en rojo, verde, azul, negro, blanco o saturado (solo informativa, no afecta al movimiento).
- **Dashboard web** en la Pi: sensores en vivo, estado del enlace, diagnóstico y ajuste de todos los parámetros.
- **Parámetros persistentes** en `config.json`, con escritura atómica.
- **Doble failsafe**: el ESP32 para los motores si no recibe órdenes en 200 ms, y la Pi detiene el robot si no recibe sensores en 0,5 s o detecta un reinicio del ESP32.
- **Arranque siempre detenido**: el robot nunca se mueve hasta pulsar INICIAR.

---

## Estructura del repositorio

```
├── ESP32_S3/                     Versión autónoma original (respaldo)
│   ├── ESP32_S3.ino
│   └── FUNCIONAMIENTO.md
├── ESP32_S3_Esclavo/
│   └── ESP32_S3_Esclavo.ino      Firmware del ESP32: sensores, actuadores y failsafe
└── RaspberryPi5/
    ├── cerebro.py                Control PID, giros, color, enlace serie y servidor web
    ├── dashboard.html            Panel web
    ├── seguidor.service          Servicio systemd para el arranque automático
    └── FUNCIONAMIENTO.md         Documentación técnica detallada
```

---

## Arquitectura

```mermaid
flowchart LR
    subgraph ESP[ESP32-S3]
        S[7 IR + TCS34725] --> TX[Tramas S / C / H / I]
        RX[Órdenes M / F / L / N] --> A[Motores, LED TCS, NeoPixel]
    end
    subgraph PI[Raspberry Pi 5]
        P[cerebro.py<br/>PID, giros, color, LED] --> W[Dashboard HTTP]
    end
    TX -- UART 460800 --> P
    P -- UART 460800 --> RX
```

| Raspberry Pi 5 (cerebro) | ESP32-S3 (esclavo) |
|---|---|
| PID: error, integral, derivada y corrección | Lee los 7 IR cada 10 ms y los envía |
| Trim de motores y límite `velocidadMax` | Lee el TCS34725 cada 100 ms (registros directos, sin esperar la integración) |
| Memoria de bifurcaciones y maniobra de giro | Aplica el PWM de los motores que ordena la Pi |
| Clasificación de color | Aplica la frecuencia PWM, el brillo del LED del TCS y el color del NeoPixel |
| Color del LED de estado | Informa de su uptime, errores y causa del último reinicio |
| Dashboard web y persistencia de parámetros | Failsafe: para los motores si la Pi deja de mandar órdenes |

### Funcionamiento interno

**ESP32 (`ESP32_S3_Esclavo.ino`)**: un `loop()` sin `delay()` que:
1. Lee y procesa las órdenes que llegan de la Pi (`leerEnlace()`).
2. Cada 100 ms lee el TCS34725 y envía `C`.
3. Cada 10 ms lee los 7 IR y envía `S`. Este envío marca el ritmo del control.
4. Cada 1 s envía `I` con su estado.
5. Si pasan 200 ms sin una orden `M`, para los motores y pone el NeoPixel en naranja.

**Pi (`cerebro.py`)**: dos hilos que comparten el estado bajo `Cerebro.lock`:
- **Hilo serie (`bucleEnlace`)**: lee las tramas del ESP32. Cada trama `S` ejecuta `pasoControl()` y la respuesta `M` se escribe de inmediato, seguida de las órdenes pendientes. Si el puerto falla, reintenta abrirlo solo.
- **Servidor HTTP (`ThreadingHTTPServer`)**: sirve el dashboard y cambia parámetros. No escribe en el puerto: encola las órdenes con `encolar()`.

En cada paso de control, si el robot está activo:
1. Si hay un giro en curso, avanza la máquina de estados del giro.
2. Si un sensor exterior baja de `umbralGiro`, recuerda la dirección del próximo giro (izquierda por defecto).
3. Si las bifurcaciones están activas y los dos laterales ven línea, empieza el giro.
4. Si no, calcula el error (promedio ponderado `-4, -2, 0, +2, +4` de los 5 IR digitales, entre -4 y +4) y aplica el PID:

```
integral   = constrain(integral + error, -50, 50)
derivativa = error - ultimoError
correccion = Kp·error + Ki·integral + Kd·derivativa

velIzq = (velocidadBase + balance) + correccion
velDer = (velocidadBase - balance) - correccion      → limitadas a ±velocidadMax
```

La maniobra de giro pasa por `PARADA` (100 ms) → `AVANCE` (150 ms) → `CIEGO` (250 ms) → `BUSQUEDA` (hasta que el sensor central ve línea, máx. 2 s).

---

## Hardware

- Raspberry Pi 5
- ESP32-S3 DevKit
- Driver de motores MX1508 / MX1616 y dos motores DC
- 5 sensores IR digitales + 2 sensores IR analógicos (exteriores)
- Sensor de color TCS34725 (I²C)
- NeoPixel integrado del DevKit (LED de estado)

### Pines del ESP32-S3

| Señal | Pin |
|---|---|
| IR exterior izquierdo / derecho (analógicos) | GPIO 1 / 2 |
| IR lateral izq., centro-izq., centro, centro-der., lateral der. (digitales) | GPIO 8, 18, 17, 16, 15 |
| Motor izquierdo IN1 / IN2 | GPIO 4 / 5 |
| Motor derecho IN3 / IN4 | GPIO 6 / 7 |
| TCS34725 SDA / SCL | GPIO 11 / 12 |
| LED del TCS / INT del TCS | GPIO 13 / 14 |
| NeoPixel | GPIO 38 (`PIN_RGB_BUILTIN`) |

### Enlace Pi ↔ ESP32

| Raspberry Pi 5 | | ESP32-S3 |
|---|:-:|---|
| GPIO 14 / TXD (pin físico 8) | → | GPIO 44 / U0RXD |
| GPIO 15 / RXD (pin físico 10) | ← | GPIO 43 / U0TXD |
| GND (pin físico 6) | ↔ | GND |

Ambas placas trabajan a 3,3 V y se conectan directamente.

> ⚠️ La UART0 del ESP32 comparte línea con el conversor USB-serie del DevKit. **Programa el ESP32 por el puerto "USB" (nativo)**, no por el "UART"/"COM", mientras la Pi esté conectada.

> ⚡ Alimenta la Pi con un regulador de 5 V / 3–5 A propio, separado del que alimenta los motores, y une las masas de la Pi, el ESP32 y el driver.

---

## Instalación

### ESP32-S3

Requisitos: Arduino IDE con el **core ESP32 3.x** y la librería **Adafruit TCS34725**.

1. Abre `ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino`.
2. Súbelo por el puerto **"USB"** del DevKit.

O con `arduino-cli`:

```
arduino-cli compile --fqbn esp32:esp32:esp32s3 ESP32_S3_Esclavo
arduino-cli upload  --fqbn esp32:esp32:esp32s3 -p <COMx> ESP32_S3_Esclavo
```

Al arrancar, el NeoPixel queda en **naranja** hasta que la Pi toma el control.

### Raspberry Pi 5 (Raspberry Pi OS Bookworm)

1. Activa la UART en GPIO 14/15 añadiendo a `/boot/firmware/config.txt`:
   ```
   dtparam=uart0=on
   ```
   En `sudo raspi-config` → *Interface Options* → *Serial Port*: **No** a la consola serie, **Sí** al hardware serie. Reinicia y comprueba que existe `/dev/ttyAMA0`.
2. Instala las dependencias y da permisos sobre el puerto serie:
   ```
   sudo apt install python3-serial
   sudo usermod -aG dialout $USER
   ```
3. Copia la carpeta `RaspberryPi5/` a la Pi, por ejemplo a `~/seguidor/`.
4. Prueba manual:
   ```
   python3 ~/seguidor/cerebro.py --puerto 8080
   ```
   Debe aparecer `-> Puerto serie /dev/ttyAMA0 abierto` y, al hablar el ESP32, `-> ESP32 conectado`. La URL del dashboard se imprime al arrancar.
5. Arranque automático (edita antes el usuario y la ruta en `seguidor.service`):
   ```
   sudo cp ~/seguidor/seguidor.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now seguidor
   journalctl -u seguidor -f
   ```
   El servicio puede usar el puerto 80 sin root gracias a `CAP_NET_BIND_SERVICE`, y se reinicia solo si falla.

Opciones de `cerebro.py`:

| Opción | Por defecto | Descripción |
|---|---|---|
| `--serie` | `/dev/ttyAMA0` | Puerto serie del ESP32 |
| `--baudios` | `460800` | Velocidad del enlace (debe coincidir con `BAUDIOS_ENLACE` del ESP32) |
| `--puerto` | `80` | Puerto del dashboard |
| `--config` | `config.json` junto al script | Archivo de parámetros |

---

## Uso

1. Enciende el robot y abre `http://<IP-de-la-Pi>/` en el navegador.
2. Comprueba que **Enlace ESP32** indica CONECTADO y que los sensores responden al pasar el robot sobre la línea.
3. Ajusta los parámetros y pulsa **Guardar Ajustes en la Raspberry Pi**.
4. Pulsa **INICIAR** para arrancar y **PARAR** para detener (funciona también durante un giro).

### Parámetros ajustables

| Parámetro | Rango | Por defecto | Descripción |
|---|---|---|---|
| `kp`, `ki`, `kd` | libre | 20 / 0 / 12 | Constantes del PID |
| `vBase` | 0–255 | 110 | Velocidad base |
| `vMax` | 0–255 | 160 | Velocidad máxima de cada motor |
| `balance` | -100 a 100 | 0 | Trim izquierda/derecha |
| `fPwm` | 100–40000 Hz | 500 | Frecuencia PWM de los motores |
| `giros` | sí / no | no | Activa las bifurcaciones |
| `umbral` | 0–4095 | 2000 | Umbral de los sensores exteriores analógicos |
| `bNeo` | 0–255 | 255 | Brillo del NeoPixel |
| `bTCS` | 0–255 | 180 | Brillo del LED del TCS34725 |

### API HTTP

| Ruta | Método | Descripción |
|---|---|---|
| `/` | GET | Dashboard |
| `/estado` | GET | JSON con sensores, color, estado, parámetros y diagnóstico |
| `/actualizar?param=valor&...` | POST | Cambia parámetros (query string). `activo=1/0` arranca o detiene el robot y no se guarda |

### Guía rápida de ajuste

1. Con el robot detenido, verifica cada sensor en el dashboard.
2. Pon el **umbral** entre el valor de los sensores analógicos sobre la marca y fuera de ella.
3. Empieza con `Ki = 0` y `Kd = 0` y sube **Kp** hasta que siga la línea aunque oscile.
4. Sube **Kd** para reducir la oscilación.
5. Si se desvía siempre hacia un lado, corrige primero con el **balance**; usa **Ki** solo si hace falta.
6. Sube **vBase** poco a poco, reajustando el PID, y deja margen hasta **vMax**.

---

## Protocolo serie

Una trama por línea, a 460800 baudios 8N1, con checksum XOR estilo NMEA:

```
<cuerpo>*<XX>\n        Ejemplo: M,120,-80*5B
```

Las tramas con checksum incorrecto se descartan y se cuentan. Las líneas que empiezan por `#` son mensajes de depuración del ESP32.

| Dirección | Trama | Frecuencia | Contenido |
|---|---|---|---|
| ESP32 → Pi | `S,ext0,lat1,cIzq2,centro3,cDer4,lat5,ext6` | 10 ms | Los 7 IR (analógicos 0–4095, digitales 0/1, `1` = línea) |
| ESP32 → Pi | `C,r,g,b,c` | 100 ms | Valores crudos del TCS34725 |
| ESP32 → Pi | `H,uptime,tcs,errores,causa` | Al arrancar | El ESP32 acaba de reiniciarse |
| ESP32 → Pi | `I,uptime,tcs,errores,causa` | 1 s | Informe de estado |
| Pi → ESP32 | `M,pwmIzq,pwmDer` | Una por cada `S` | Velocidades con signo (±255). Sirve también de latido |
| Pi → ESP32 | `F,hz` | Al conectar o cambiar `fPwm` | Frecuencia PWM de los motores |
| Pi → ESP32 | `L,brillo` | Al conectar o cambiar `bTCS` | Brillo del LED del TCS |
| Pi → ESP32 | `N,r,g,b` | Al cambiar de estado o `bNeo` | Color del NeoPixel |

---

## LED de estado (NeoPixel)

| Color | Significado |
|---|---|
| 🟠 Naranja | ESP32 arrancando, esperando a la Pi o sin órdenes (failsafe) |
| 🔴 Rojo | Pi conectada, robot detenido |
| 🟢 Verde | Robot en marcha |

---

## Diagnóstico

- **Reinicios del ESP32**: el dashboard muestra un banner rojo con la causa (`POWER_ON`, `RESET_EXTERNO`, `CRASH / PANIC`, `WATCHDOG`, `BROWNOUT`…). Un `BROWNOUT` suele indicar caídas de tensión por los picos de corriente de los motores.
- **Tramas erróneas**: es normal que suban unas pocas en cada arranque del ESP32 (su ROM imprime el mensaje de arranque por la misma UART). Si suben de forma continua, revisa el cableado TX/RX/GND y aléjalo de los cables de los motores.
- **Log de la Pi**: `journalctl -u seguidor -f` muestra conexiones, reinicios del ESP32 y pérdidas de enlace.
- **Tras cualquier corte** del enlace o reinicio el robot queda detenido; hay que volver a pulsar INICIAR.

Más detalles en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).
