# Seguidor de Línea PID — Raspberry Pi 5 + ESP32-S3

Robot seguidor de línea con control PID, memoria de bifurcaciones, sensor de color y panel web de ajuste en vivo. El trabajo se reparte entre dos placas:

- **Raspberry Pi 5 (cerebro)**: [`RaspberryPi5/cerebro.py`](RaspberryPi5/cerebro.py) toma **todas** las decisiones (PID, giros en intersecciones, clasificación de color, LED de estado) y sirve el dashboard web.
- **ESP32-S3 (esclavo)**: [`ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino`](ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino) lee los sensores, se los envía a la Pi y aplica a los motores y LEDs lo que la Pi ordena. Solo conserva comportamiento de seguridad.

Las dos placas se comunican por **UART a 460800 baudios** con un protocolo de texto con checksum.

> La versión autónoma original (todo en el ESP32, con Wi-Fi propio) sigue en [`ESP32_S3/`](ESP32_S3/) como respaldo.
> La documentación técnica completa de esta versión está en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).

**¿Primera vez?** Ve directo a la [Guía paso a paso](#guía-paso-a-paso-del-repositorio-al-carrito-en-marcha).
**Trabajo pendiente:** [`PENDIENTES.md`](PENDIENTES.md) (lecturas de color falsas y patinaje en el giro de calibración).

---

## Características

- **PID a 100 Hz**: el ESP32 envía los 7 sensores IR cada 10 ms y la Pi responde con las velocidades de los motores.
- **Bifurcaciones en Y con marca**: una marca negra previa (sensores exteriores) indica el lado; al verla el carrito baja a `vMinima`, al encontrar la Y toma esa rama sin detenerse (izquierda si no hubo marca) y recupera la velocidad; si las ramas se vuelven a unir, ignora la unión para no confundirla con otra marca. Botón para activar o desactivar la detección. Ver [`FUNCIONAMIENTO.md`, sección 5.3c](RaspberryPi5/FUNCIONAMIENTO.md).
- **Dos perfiles de velocidad** (normal y rápido), cada uno con su velocidad base y su velocidad máxima, seleccionables desde el dashboard. En el rápido, un **freno en curvas** opcional baja la velocidad según el error.
- **Calibración antes de cada intento**: el carrito gira sobre sí mismo, mide el mínimo y el máximo de cada sensor exterior y fija un umbral propio para cada uno.
- **Giro no bloqueante**: la maniobra en la intersección es una máquina de estados; el dashboard y el botón PARAR funcionan durante el giro.
- **Sensor de color TCS34725**: clasificación en rojo, verde, azul, negro, blanco o saturado.
- **Acciones por color**: al detectar rojo, verde o azul, el carrito cambia de perfil de velocidad, se detiene 5 s o retrocede 1,5 s en línea recta (siempre a la velocidad del perfil normal). La acción de cada color se elige en el dashboard antes de cada intento y no se puede cambiar con el carrito en marcha (el dashboard muestra un mensaje de error).
- **Conteo de segmentos de color**: el dashboard muestra en vivo cuántos segmentos rojos, verdes y azules ha encontrado el carrito. Se pone a cero en cada ARRANCAR y se conserva al PARAR.
- **Dashboard web** en la Pi: sensores en vivo, estado del enlace, diagnóstico y ajuste de todos los parámetros.
- **Wi-Fi sin depender de una sola red**: al arrancar, la Pi se conecta a cualquier red que ya conozca; si no hay ninguna, crea su propio hotspot **`Seguidor-Config`** con el dashboard completo en `http://10.42.0.1/`, desde donde se puede correr igual o conectar la Pi a otra red.
- **Parámetros persistentes** en `config.json`, con escritura atómica.
- **Doble failsafe**: el ESP32 para los motores si no recibe órdenes en 200 ms, y la Pi detiene el robot si no recibe sensores en 0,5 s o detecta un reinicio del ESP32.
- **Arranque siempre detenido**: el robot nunca se mueve hasta pulsar ARRANCAR (tras calibrar, pulsar INICIAR y asignar las acciones de color).

---

## Estructura del repositorio

```
├── PENDIENTES.md                 Trabajo pendiente y estado actual
├── ESP32_S3/                     Versión autónoma original (respaldo)
│   ├── ESP32_S3.ino
│   └── FUNCIONAMIENTO.md
├── ESP32_S3_Esclavo/
│   └── ESP32_S3_Esclavo.ino      Firmware del ESP32: sensores, actuadores y failsafe
└── RaspberryPi5/
    ├── cerebro.py                Control PID, giros, color, enlace serie y servidor web
    ├── wifi.py                   Wi-Fi: redes conocidas y hotspot de configuración (nmcli)
    ├── dashboard.html            Panel web
    ├── seguidor.service          Servicio systemd para el arranque automático
    ├── 50-seguidor-wifi.rules    Regla polkit: permite al servicio gestionar el Wi-Fi
    ├── FUNCIONAMIENTO.md         Documentación técnica detallada
    └── pruebas/                  Pruebas de simulación sin hardware (ejecutar_pruebas.py)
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

En cada paso de control, si hay una calibración en curso, avanza la máquina de estados de la calibración. Si no, y el robot está activo:
1. Si hay un giro en curso, avanza la máquina de estados del giro.
2. Si un sensor exterior supera su umbral (el calibrado; sobre la marca leen valores altos), recuerda la dirección del próximo giro (izquierda por defecto).
3. Si las bifurcaciones están activas y los dos laterales ven línea, empieza el giro.
4. Si no, calcula el error (promedio ponderado `-4, -2, 0, +2, +4` de los 5 IR digitales, entre -4 y +4) y aplica el PID:

```
integral   = constrain(integral + error, -50, 50)
derivativa = error - ultimoError
correccion = Kp·error + Ki·integral + Kd·derivativa

velIzq = (velocidadBase + balance) + correccion
velDer = (velocidadBase - balance) - correccion      → limitadas a ±velocidadMax
```

`velocidadBase` y `velocidadMax` son las del perfil activo (normal o rápido). El PID, el balance y la maniobra de giro son comunes a los dos perfiles.

La maniobra de giro pasa por `PARADA` (100 ms) → `AVANCE` (150 ms) → `CIEGO` (250 ms) → `BUSQUEDA` (hasta que el sensor central ve línea, máx. 2 s).

La calibración gira el carrito **3 vueltas de 360° sobre sí mismo** hacia la izquierda (motor derecho adelante, izquierdo atrás) a `calibVelocidad` (170 por defecto, ajustable en el dashboard), con un golpe de arranque inicial de 150 ms a la velocidad máxima del perfil rápido, porque el motor derecho no arranca con un PWM bajo pero sí lo mantiene una vez girando, para que los dos sensores exteriores crucen la línea. Las vueltas se detectan con el sensor central (cuenta las veces que vuelve a ver la línea), así que no depende de cuánto patinen las ruedas. Al terminar comprueba si los dos sensores tienen suficiente contraste: si es así, el umbral de cada uno pasa a ser el punto medio entre su mínimo y su máximo; si no, falla. Los detalles y los parámetros están en [`FUNCIONAMIENTO.md`, sección 5.5](RaspberryPi5/FUNCIONAMIENTO.md#55-calibración-de-los-sensores-exteriores).

---

## Hardware

- Raspberry Pi 5 con tarjeta microSD (16 GB o más)
- ESP32-S3 DevKit (con dos puertos USB-C: "USB" y "UART"/"COM")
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

## Guía paso a paso: del repositorio al carrito en marcha

Sigue las partes en orden la primera vez. Para el uso diario basta con la [Parte 10](#parte-10-uso-diario-iniciar-y-detener-el-carrito).

Qué necesitas además del carrito:
- Un PC con Windows, macOS o Linux y un cable USB-C **de datos** (algunos cables solo cargan).
- Un lector de tarjetas microSD.
- Una red Wi-Fi a la que se conecten tanto la Pi como el dispositivo (PC o móvil) desde el que abrirás el dashboard. Solo hace falta para la instalación: después, si la Pi no encuentra ninguna red conocida, crea su propio hotspot (Parte 8).

### Parte 1. Descargar el proyecto en el PC

1. Descarga el repositorio, con Git:
   ```
   git clone https://github.com/AEspinosa01/Seguidor_de_Linea.git
   ```
   o desde GitHub con **Code → Download ZIP** y descomprímelo.
2. Dentro tendrás las carpetas `ESP32_S3_Esclavo/` (va al ESP32) y `RaspberryPi5/` (va a la Pi).

### Parte 2. Programar el ESP32-S3

**2.1 Instalar el Arduino IDE y el soporte para ESP32** (solo la primera vez)

1. Instala el [Arduino IDE 2](https://www.arduino.cc/en/software).
2. Abre **Archivo → Preferencias** y en **URLs adicionales de gestor de tarjetas** pega:
   ```
   https://espressif.github.io/arduino-esp32/package_esp32_index.json
   ```
3. Abre **Herramientas → Placa → Gestor de tarjetas**, busca **esp32** (de *Espressif Systems*) e instala una versión **3.x**. La 2.x no sirve: el código usa funciones que solo existen en la 3.x.
4. Abre **Herramientas → Gestionar bibliotecas**, busca **Adafruit TCS34725** e instálala. Cuando pregunte por las dependencias (Adafruit BusIO), elige **Instalar todo**.

**2.2 Abrir y configurar el sketch**

1. Abre `ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino` con **Archivo → Abrir**.
2. En **Herramientas** configura:
   - **Placa**: `esp32` → **ESP32S3 Dev Module**.
   - **USB CDC On Boot**: **Enabled** (recomendado: así los mensajes de depuración salen por el puerto USB y no viajan por el enlace con la Pi).
   - El resto de opciones, por defecto.

**2.3 Subir el programa**

1. Si el ESP32 ya está cableado a la Pi, apaga la Pi o desconecta el cable de GPIO 44.
   No es necesario si usas el puerto "USB", pero es lo más seguro la primera vez.
2. Conecta el cable al puerto marcado **"USB"** del DevKit (no al "UART"/"COM").
3. En **Herramientas → Puerto** elige el COM que aparece al conectarlo (en Windows suele mostrarse como *USB JTAG/serial debug unit*).
4. Pulsa **Subir** (flecha →) y espera a ver **"Hard resetting via RTS pin..."** o **"Subida completada"**.
5. Si falla con *"Failed to connect"* o el puerto no aparece: mantén pulsado **BOOT**, pulsa y suelta **RST**, suelta **BOOT** y vuelve a pulsar **Subir**. Al terminar, pulsa **RST** una vez.

**2.4 Comprobar que funciona**

1. El NeoPixel del ESP32 se queda en **naranja**: está esperando a la Pi. Es lo esperado.
2. Opcional: abre **Herramientas → Monitor serie** a **115200** baudios y pulsa **RST**. Deberías ver:
   ```
   # -> Causa del último reinicio: RESET_EXTERNO (Botón EN/Reset presionado)
   # -> Sensor TCS34725 detectado.
   # -> Esperando órdenes de la Raspberry Pi...
   ```
   Si aparece `! ADVERTENCIA: TCS34725 no encontrado`, revisa el cableado del sensor de color (SDA 11, SCL 12). El carrito funciona igual, pero sin lectura de color.

### Parte 3. Preparar la Raspberry Pi 5

**3.1 Instalar el sistema operativo**

1. Instala [Raspberry Pi Imager](https://www.raspberrypi.com/software/) en el PC y mete la microSD en el lector.
2. Elige:
   - **Dispositivo**: Raspberry Pi 5.
   - **Sistema operativo**: Raspberry Pi OS (other) → **Raspberry Pi OS Lite (64-bit)**. No hace falta escritorio y así la Pi tiene menos carga.
   - **Almacenamiento**: tu microSD.
3. Cuando pregunte por la personalización, pulsa **Editar ajustes**:
   - **General**: nombre de host `seguidor`, un usuario y contraseña (apúntalos), el Wi-Fi (SSID, contraseña y país) y la zona horaria.
   - **Servicios**: activa **SSH** con autenticación por contraseña.
4. Graba la tarjeta, métela en la Pi y enciéndela con su fuente. Espera 1–2 minutos al primer arranque.

**3.2 Conectarse por SSH desde el PC**

En una terminal del PC (PowerShell en Windows):
```
ssh <usuario>@seguidor.local
```
Responde `yes` la primera vez y escribe la contraseña. Si `seguidor.local` no responde, busca la IP de la Pi en la página de tu router y usa `ssh <usuario>@<IP>`.

Todos los comandos de las partes 3 a 6 se escriben **en esta sesión SSH**, salvo que se indique lo contrario.

**3.3 Instalar dependencias**

```
sudo apt update
sudo apt install -y python3-serial git
sudo usermod -aG dialout $USER
```
El último comando da permiso a tu usuario para usar el puerto serie (se aplica tras reiniciar).

**3.4 Activar la UART de los GPIO 14/15**

1. Añade la línea que activa la UART0:
   ```
   echo "dtparam=uart0=on" | sudo tee -a /boot/firmware/config.txt
   ```
2. Desactiva la consola por puerto serie (si no, Linux escribiría en el enlace con el ESP32):
   ```
   sudo raspi-config
   ```
   **Interface Options → Serial Port**:
   - *"Would you like a login shell to be accessible over serial?"* → **No**
   - *"Would you like the serial port hardware to be enabled?"* → **Yes**

   Sal con **Finish**.
3. Reinicia:
   ```
   sudo reboot
   ```
4. Vuelve a conectarte por SSH y comprueba:
   ```
   ls -l /dev/ttyAMA0      # debe existir
   groups                  # debe incluir "dialout"
   ```

### Parte 4. Pasar los archivos a la Raspberry Pi

El programa vivirá en la carpeta `~/seguidor/` de la Pi. Elige **una** de estas opciones.

**Opción A: clonar desde GitHub en la propia Pi** (en la sesión SSH)

El repositorio es **privado**, así que GitHub no acepta la contraseña de tu cuenta: hay que usar un *Personal Access Token*.

1. Crea el token en GitHub (desde el PC o el móvil): **Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token (classic)**. Ponle un nombre (por ejemplo `raspberry-seguidor`), una caducidad y marca el permiso **`repo`**. Copia el token (`ghp_...`): solo se muestra una vez.
2. En la Pi, indica a git que guarde las credenciales para no repetirlas en cada `git pull`:
   ```
   git config --global credential.helper store
   ```
   Esto guarda el token en texto plano en `~/.git-credentials`. Es aceptable en una Pi personal, no en un equipo compartido.
3. Clona y crea la carpeta de trabajo:
   ```
   git clone https://github.com/AEspinosa01/Seguidor_de_Linea.git ~/Seguidor_de_Linea
   cp -r ~/Seguidor_de_Linea/RaspberryPi5 ~/seguidor
   ```
   Cuando pregunte `Username`, escribe tu usuario de GitHub (`AEspinosa01`); en `Password`, pega el **token**. No se ve nada al escribir o pegar, es normal.

Si `~/seguidor` ya existía, `cp -r` crea `~/seguidor/RaspberryPi5` dentro en vez de reemplazarla; copia entonces solo los archivos (`cerebro.py`, `wifi.py`, `dashboard.html`, `seguidor.service`, `50-seguidor-wifi.rules`).

**Opción B: copiar desde el PC con `scp`** (en una terminal **del PC**, dentro de la carpeta del proyecto)
```
scp -r RaspberryPi5 <usuario>@seguidor.local:seguidor
```
Esto crea `~/seguidor/` en la Pi con todo el contenido de `RaspberryPi5/`. Hazlo solo si `~/seguidor/` todavía no existe; si ya existe, `scp` crearía `~/seguidor/RaspberryPi5/` dentro.

**Opción C: con interfaz gráfica**: usa [WinSCP](https://winscp.net/) (Windows) o FileZilla, conéctate por SFTP a `seguidor.local` con tu usuario y arrastra el contenido de `RaspberryPi5/` a una carpeta nueva `/home/<usuario>/seguidor/`.

Comprueba en la Pi:
```
ls ~/seguidor
# 50-seguidor-wifi.rules  cerebro.py  dashboard.html  FUNCIONAMIENTO.md  pruebas  seguidor.service  wifi.py
```

### Parte 5. Cablear el enlace y la alimentación

Hazlo con **todo apagado** (Pi, ESP32 y baterías desconectadas).

1. Une los tres cables del enlace (ver [Enlace Pi ↔ ESP32](#enlace-pi--esp32)):
   - Pin físico **8** de la Pi (GPIO 14, TX) → **GPIO 44** del ESP32.
   - Pin físico **10** de la Pi (GPIO 15, RX) → **GPIO 43** del ESP32.
   - Pin físico **6** de la Pi (GND) → **GND** del ESP32.

   TX de una placa va siempre a RX de la otra. Usa cables cortos y alejados de los cables de los motores.
2. Alimenta la Pi desde la batería con su **propio regulador de 5 V (3 A o más)** a su conector USB-C. No la alimentes desde el mismo regulador que los motores: los picos de corriente la reiniciarían. Si la Pi avisa de que la fuente no da 5 A, es normal y no afecta al carrito.
3. Alimenta el ESP32 y el driver de motores como en el montaje original.
4. Asegúrate de que las masas (GND) de la Pi, el ESP32 y el driver están unidas.
5. **No conectes nada al puerto "UART"/"COM" del ESP32** mientras esté cableado a la Pi.

### Parte 6. Primera prueba manual

1. Enciende el carrito con las **ruedas en el aire** (ponlo sobre algo para que no toquen el suelo).
2. En la sesión SSH, arranca el cerebro a mano en el puerto 8080:
   ```
   python3 ~/seguidor/cerebro.py --puerto 8080
   ```
3. Deberías ver algo así:
   ```
   =============================================
     CEREBRO DEL SEGUIDOR EN MARCHA
     DASHBOARD: http://192.168.1.50:8080/
   =============================================
   -> Puerto serie /dev/ttyAMA0 abierto a 460800 baudios.
   -> ESP32 conectado. Causa de su último reinicio: POWER_ON (...)
   ```
   El NeoPixel del ESP32 pasa de **naranja** a **rojo**: la Pi ha tomado el control.
4. Abre en el navegador la dirección que aparece en `DASHBOARD:` y comprueba que **Enlace ESP32** dice **CONECTADO**.
5. Detén la prueba con **Ctrl + C**.

Si algo no sale como se describe, consulta [Solución de problemas](#solución-de-problemas).

### Parte 7. Arranque automático al encender

Así el cerebro arranca solo cada vez que se enciende la Pi, en el puerto 80.

1. Ajusta el servicio a tu usuario y carpeta (el archivo trae `pi` y `/home/pi/seguidor`):
   ```
   sed -i "s/User=pi/User=$USER/; s#/home/pi/seguidor#$HOME/seguidor#g" ~/seguidor/seguidor.service
   grep -E "User=|seguidor" ~/seguidor/seguidor.service
   ```
   Comprueba que `User=`, `WorkingDirectory=` y `ExecStart=` muestran tu usuario.
2. Da permiso al servicio para gestionar el Wi-Fi (conectar a redes nuevas y crear el hotspot). La regla trae el usuario `pi`; ajústala y cópiala:
   ```
   sed -i "s/subject.user == \"pi\"/subject.user == \"$USER\"/" ~/seguidor/50-seguidor-wifi.rules
   sudo cp ~/seguidor/50-seguidor-wifi.rules /etc/polkit-1/rules.d/
   nmcli device wifi list             # debe listar redes sin pedir sudo
   ```
   Comprueba también que el país Wi-Fi está configurado (`sudo raspi-config` → *Localisation Options* → *WLAN Country*); sin él la Pi no puede crear el hotspot.
3. Instala el servicio y actívalo:
   ```
   sudo cp ~/seguidor/seguidor.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now seguidor
   ```
4. Comprueba que está en marcha:
   ```
   systemctl status seguidor          # debe decir "active (running)"
   journalctl -u seguidor -n 20       # últimas líneas del log, con la URL del dashboard
   ```
5. Prueba un reinicio completo (`sudo reboot`): al volver, el NeoPixel debe pasar a rojo sin que hagas nada.

A partir de aquí el servicio usa el puerto serie. Si alguna vez quieres volver a probar a mano (Parte 6), detenlo antes con `sudo systemctl stop seguidor`, y vuelve a arrancarlo después con `sudo systemctl start seguidor`.

### Parte 8. Abrir el dashboard

1. Conecta el PC o el móvil **a la misma red Wi-Fi** que la Pi.
2. Abre `http://seguidor.local/`. Si no carga, usa la IP: la ves con `hostname -I` en la Pi o en el log (`journalctl -u seguidor -n 20`).
   **Si la Pi no encuentra ninguna red conocida** (por ejemplo, en otro edificio), a los ~45 s de encender crea su propia red Wi-Fi **`Seguidor-Config`** (contraseña por defecto `seguidor2026`; cámbiala en `config.json`, ver [FUNCIONAMIENTO.md, sección 14](RaspberryPi5/FUNCIONAMIENTO.md#14-wi-fi-redes-conocidas-y-hotspot-de-configuración)). Conecta el móvil a esa red y abre **`http://10.42.0.1/`**: el dashboard funciona completo, así que puedes correr sin router. Para conectar la Pi a una red nueva, usa la tarjeta **Wi-Fi de la Raspberry Pi** al final de la página: elige la red, escribe la contraseña y pulsa **CONECTAR**. La red queda guardada y en adelante la Pi se conecta sola. Los cambios de red solo se permiten con el carrito detenido.
3. En la parte superior verás:
   - **Enlace ESP32**: debe decir **CONECTADO**.
   - **Uptime** del ESP32 y de la Pi, que van subiendo.
   - **Tramas erróneas (Pi / ESP32)**: unas pocas al arrancar son normales.
   - **ESTADO: DETENIDO** y **PRÓXIMO GIRO: IZQUIERDA (DEFAULT)**.

### Parte 9. Puesta a punto (la primera vez y al cambiar de pista)

Haz todo con el carrito **DETENIDO** (NeoPixel rojo) salvo donde se indique.

**9.1 Sensores digitales**

1. Pon el carrito sobre la pista y desplázalo con la mano de lado a lado sobre la línea.
2. En **Sensores en Vivo**, cada recuadro digital (L. IZQ, C. IZQ, CENTRO, C. DER, L. DER) se ilumina y marca `1` cuando su sensor ve la línea.
3. Comprueba que se encienden **en orden de izquierda a derecha** según mueves el carrito. Si un sensor no se enciende nunca o siempre está encendido, ajusta la sensibilidad de su módulo (normalmente con su potenciómetro) o revisa su cable.

**9.2 Calibración de los sensores de memoria (analógicos)**

Los sensores exteriores se calibran solos, y hay que hacerlo **antes de cada intento**: INICIAR no funciona sin una calibración correcta y cada calibración sirve para un solo INICIAR.

1. Coloca el carrito **sobre la línea, centrado**, con espacio libre para girar sobre sí mismo.
2. Pulsa **CALIBRAR SENSORES EXTERIORES**. El NeoPixel se pone **azul** y el estado dice **CALIBRANDO SENSORES**: el carrito da 3 vueltas completas sobre sí mismo (unos 3–9 s) y queda casi donde empezó. Necesita la línea **bajo el sensor central al empezar**, en un tramo recto y con espacio libre alrededor.
3. Al terminar, el recuadro de calibración muestra el mínimo, el máximo y el umbral de cada sensor:
   - **OK (lista para INICIAR)**: correcto.
   - **FALLÓ: poco contraste (izq X, der Y…)**: la vuelta se completó pero algún sensor exterior no vio diferencia entre la línea y el fondo: revisa su altura y sensibilidad.
   - **FALLÓ: no completó la vuelta (X de Y pasadas)**: el carrito no está sobre la línea, gira muy poco (sube **Velocidad del giro** en *Giro de calibración*) o solo hay línea delante (pon **Pasadas por la línea** en 1). Ver [`FUNCIONAMIENTO.md`, sección 5.5](RaspberryPi5/FUNCIONAMIENTO.md#55-calibración-de-los-sensores-exteriores). Los cambios del dashboard valen al momento, sin reiniciar; *Último giro de calibración* muestra lo que tardó la vuelta y el contraste.
4. Comprueba que los recuadros **MEM. IZQ** y **MEM. DER** se iluminan al pasar sobre una marca de bifurcación.

El campo **Umbral manual** solo se usa mientras no hay ninguna calibración (por ejemplo, justo después de encender).

**9.3 Sensor de color y referencias** (necesario para las acciones por color)

1. **Brillo del LED.** Ajusta **Brillo TCS LED**: si sobre el fondo muestra **SATURADO (BAJAR LED)** o CLEAR se acerca a 9800, bájalo. Guarda. Hazlo **antes** del paso 2: al cambiar el brillo del LED, las referencias se borran solas.
2. **Guardar referencias.** Con el carrito **detenido**, en la tarjeta *Sensor de Color RGB*:
   1. Pon el sensor sobre el **fondo blanco**, espera un segundo (para que el valor se estabilice) y pulsa **FONDO**.
   2. Repite sobre la **línea negra** (botón **LÍNEA**) y sobre cada marca de color (**ROJO**, **VERDE** y **AZUL**).

   Cada botón guarda el promedio del último medio segundo.
3. **Comprobar.** **Clasificación** debe decir **POR REFERENCIAS**. Si dice *AUTOMÁTICA (faltan: …)*, guarda las que faltan.
4. **Verificar.** Mueve el carrito con la mano sobre la pista. El sensor debe mostrar:
   - **BLANCO / OTRO** sobre el fondo y **OSCURO / NEGRO** sobre la línea, también en los bordes entre ambos;
   - el color correcto sobre cada marca.

   Si algo se confunde, vuelve a guardar esa referencia con el sensor bien centrado sobre la superficie.
5. **Ajustar el margen.** La línea **Color más parecido** muestra, en cada lectura, el color de acción más cercano, su **desvío** y si queda **DENTRO** o **FUERA** del margen. Solo los colores DENTRO del margen cuentan, y además tienen que repetirse en varias lecturas seguidas.
   - Pon el sensor sobre cada marca y mira su desvío (normalmente pocos %).
   - Pásalo por el fondo, la línea y los bordes, y mira qué desvío alcanzan.
   - En el panel de ajustes, deja el **Margen de color** entre ambos valores: por encima del desvío de las marcas y por debajo del de las lecturas falsas.
   - Si aún hay falsas, sube **Lecturas seguidas para confirmar** (2 por defecto).
   - Si el color tarda en detectarse, baja el **Intervalo de lectura de color** (100 ms por defecto; 40 ms con confirmación 2 detecta en unos 80 ms; no bajes de ~30 ms, la integración del sensor ya son 24 ms).
   - Guarda.

Las referencias se guardan en `config.json` y se conservan al reiniciar. Vuelve a guardarlas si cambias de pista, de iluminación o de altura del sensor. **BORRAR REFERENCIAS** vuelve a la clasificación automática, que con el LED a 255 confunde el fondo blanco con ROJO. Por eso, **sin las cinco referencias los colores no disparan acciones**: el panel de acciones lo avisa.

**9.4 Comprobar el sentido de los motores** (con las ruedas en el aire)

1. Con **PERFIL: NORMAL**, pon valores suaves: **Velocidad Base** 180 (el mínimo para que el carrito venza la inercia), **Velocidad Máx** 220, **Kp** 10, **Ki** 0, **Kd** 0. Guarda.
2. Calibra con el carrito **en la pista** (Parte 9.2): en el aire la calibración falla. Luego levántalo; la calibración sigue valiendo hasta que pulses INICIAR.
3. Pon una tira de la pista bajo el sensor **CENTRO**, pulsa **INICIAR**, asigna cualquier acción a los tres colores y pulsa **ARRANCAR**: las dos ruedas deben girar **hacia delante** a la misma velocidad.
   - Si una rueda gira hacia atrás, intercambia los dos cables de ese motor en el driver.
4. Mueve la línea bajo los sensores de la **izquierda**: la rueda **derecha** debe acelerar y la izquierda frenar (el carrito corrige hacia la línea). Con la línea a la derecha, al revés.
   - Si ocurre lo contrario, los motores izquierdo y derecho están intercambiados en el driver.
5. Pulsa **PARAR**.

**9.5 Ajustar el PID en la pista**

1. Pon el carrito en la pista con el sensor central sobre la línea, pulsa **CALIBRAR**, espera al **OK**, pulsa **INICIAR**, asigna las acciones de color, pulsa **ARRANCAR** y observa. Pulsa **PARAR** para cambiar valores y **Guardar**, y vuelve a **CALIBRAR** antes de cada nuevo intento.
2. Sube **Kp** poco a poco hasta que el carrito siga la línea, aunque oscile.
3. Sube **Kd** para reducir la oscilación. Como referencia, los valores por defecto son Kp 20 y Kd 12.
4. Si con la línea recta el carrito se va siempre hacia un lado, corrige con **Trim Balance** (positivo acelera la rueda izquierda). Usa **Ki** solo si el balance no basta.
5. Ve subiendo **Velocidad Base** del perfil normal y reajusta Kp/Kd. Deja **Velocidad Máx** unos 40–60 puntos por encima de la base para que el PID tenga margen. Por debajo de unos **180** el carrito no vence la inercia.
6. Cuando el perfil normal vaya bien, pulsa **PERFIL** hasta que diga **RÁPIDO** y ajusta su **Velocidad Base** y **Velocidad Máx** (grupo *Perfil rápido*). Kp, Ki y Kd son comunes, así que el PID tiene que funcionar en los dos; si el rápido oscila demasiado, busca un Kp/Kd que sirva para ambos o baja su velocidad.
   Si en el rápido el carrito se sale en las curvas, sube **Freno en curvas** (0 = desactivado; prueba 20 y sube de 10 en 10): en las rectas va a la velocidad rápida y en las curvas baja, sin pasar de la base del perfil normal.
7. Si la pista tiene bifurcaciones en Y, deja el botón **DETECCIÓN DE BIFURCACIONES** en **ACTIVADA** (se guarda al momento) y ajusta la velocidad mínima `vMinima` según la batería.

Los valores guardados quedan en `~/seguidor/config.json` y se conservan entre reinicios.

> El formulario de ajustes carga los valores solo al abrir la página. Si el dashboard llevaba tiempo abierto o alguien cambió ajustes desde otro dispositivo, **recarga la página antes de guardar**: el botón Guardar envía todos los campos a la vez.

### Parte 10. Uso diario: iniciar y detener el carrito

1. **Encender**: conecta la batería / enciende el carrito. El NeoPixel se pone **naranja** (el ESP32 espera a la Pi).
2. **Esperar a la Pi**: en 30–60 s la Pi arranca, el servicio toma el control y el NeoPixel pasa a **rojo** (conectado, detenido).
3. **Abrir el dashboard** en `http://seguidor.local/` y comprobar **Enlace ESP32: CONECTADO**. Si la Pi no encontró ninguna red conocida, conéctate a su red **`Seguidor-Config`** y abre `http://10.42.0.1/` (Parte 8).
4. **Colocar el carrito** sobre la línea, con el sensor central encima.
5. **Revisar** que **DETECCIÓN DE BIFURCACIONES** y **LECTURA DE COLORES** están como quieres para esta pista (con la lectura de colores desactivada, los colores no hacen nada y no hay que asignar acciones) y elegir el perfil con el botón **PERFIL** (NORMAL o RÁPIDO; el botón muestra la base y la máxima del perfil activo).
6. **CALIBRAR**: el NeoPixel se pone **azul**, el carrito da 3 vueltas sobre sí mismo. Espera a que la calibración diga **OK (lista para INICIAR)** (Parte 9.2).
7. **INICIAR**: se abre el panel **Acción para cada color**, con un desplegable para ROJO, VERDE y AZUL. Elige en cada uno:
   - **Cambiar perfil normal/rápido**: alterna entre los dos perfiles de velocidad y sigue sin parar.
   - **Detenerse 5 s**: para 5 s y continúa. Aunque la lectura parpadee en el borde de la marca, no vuelve a frenar sobre la misma marca.
   - **Retroceder 1,5 s**: va marcha atrás en recto 1,5 s, siempre a la velocidad base del perfil normal aunque vaya en el rápido (sin PID), y continúa con el perfil que llevaba. Al volver a pasar por esa misma marca no repite la acción.

   Puedes repetir acción entre colores. El botón **ARRANCAR** se habilita cuando los tres colores tienen acción; **CANCELAR** cierra el panel. Si la **LECTURA DE COLORES** está desactivada, el panel no muestra los desplegables y **ARRANCAR** está habilitado desde el principio.
8. **ARRANCAR**: el NeoPixel se pone **verde** y el estado pasa a **CORRIENDO**. Durante la carrera el estado también puede mostrar **GIRANDO EN BIFURCACIÓN**, **DETENIDO POR COLOR (5 s)** o **RETROCEDIENDO POR COLOR (3 s)**. El recuadro de acciones muestra la última que se ejecutó.
9. **PARAR**: el carrito se detiene al instante, incluso en mitad de un giro o de una acción de color. NeoPixel **rojo**. Si un color cambió el perfil, vuelve al elegido en el dashboard.
10. **Siguiente intento**: vuelve a colocar el carrito y repite desde el paso 6. Cada calibración vale para un solo arranque y las acciones se eligen de nuevo cada vez.

Comportamientos de seguridad que conviene conocer:
- Si se reinicia el ESP32 o se corta el enlace, el carrito **se detiene solo** (también si estaba calibrando o en una acción de color) y hay que repetir CALIBRAR → INICIAR → acciones → ARRANCAR. Si el ESP32 se reinició, el dashboard muestra un banner rojo con la causa.
- Si la Pi deja de mandar órdenes, el ESP32 para los motores en 200 ms y pone el NeoPixel en **naranja**.
- Con el enlace caído, **INICIAR no hace nada**.
- Si pierde la línea de golpe **yendo centrado** (por ejemplo al cruzar una marca de color), sigue **recto sin corregir** durante `rectoPerdida` ms (300 por defecto). Si ya iba torcido, o pasado ese tiempo, sigue corrigiendo hacia el último lado donde la vio. Si pasan más de `perdidaLinea` ms (1000 por defecto) sin que ningún sensor digital la vea, **se detiene solo** y el dashboard dice *Motivo de la última parada: PÉRDIDA DE LÍNEA*; hay que repetir CALIBRAR → INICIAR → ARRANCAR. No cuenta durante giros, pausas ni reversas.

### Parte 11. Apagar

1. Pulsa **PARAR**.
2. Apaga la Pi de forma ordenada para no dañar la microSD:
   ```
   ssh <usuario>@seguidor.local "sudo shutdown -h now"
   ```
   o pulsa una vez el botón de encendido de la Pi 5 (en Raspberry Pi OS Lite apaga directamente).
3. Espera unos 10 s a que el LED verde de la Pi deje de parpadear y desconecta la batería.

### Parte 12. Actualizar el código más adelante

**ESP32**: repite la [Parte 2.3](#parte-2-programar-el-esp32-s3) por el puerto **"USB"**. Puede quedarse cableado a la Pi: la Pi detectará el reinicio, detendrá el carrito y le volverá a enviar la configuración.

**Raspberry Pi** (en la sesión SSH), si usaste la opción A (usa el token guardado; si el token caducó, genera otro y vuelve a introducirlo cuando `git pull` lo pida):
```
cd ~/Seguidor_de_Linea && git pull
cp RaspberryPi5/cerebro.py RaspberryPi5/wifi.py RaspberryPi5/dashboard.html ~/seguidor/
sudo systemctl restart seguidor
```
Si usaste la opción B, copia desde el PC solo los archivos cambiados:
```
scp RaspberryPi5/cerebro.py RaspberryPi5/wifi.py RaspberryPi5/dashboard.html <usuario>@seguidor.local:seguidor/
```
y luego, en la Pi, `sudo systemctl restart seguidor`.

Copiar solo esos archivos conserva tu `config.json` (los ajustes) y el `seguidor.service` ya adaptado a tu usuario.

**Si vienes de una versión sin gestión de Wi-Fi** (sin `wifi.py`), haz además una vez la Parte 7, pasos 2 y 3: instala la regla polkit y vuelve a copiar `seguidor.service` (ajustando usuario y ruta, como en el paso 1) y ejecuta `sudo systemctl daemon-reload` antes de reiniciar el servicio. El ESP32 **no** hay que reprogramarlo.

### Solución de problemas

| Síntoma | Causa probable y solución |
|---|---|
| El Arduino IDE no encuentra el puerto o falla la subida | Cable solo de carga, o estás en el puerto "UART". Usa un cable de datos en el puerto "USB" y el truco BOOT + RST de la Parte 2.3. |
| Error de compilación con `analogWriteFrequency` o `neopixelWrite` | Tienes el core ESP32 2.x. Actualiza a 3.x en el gestor de tarjetas. |
| `ssh: Could not resolve hostname seguidor.local` | Usa la IP de la Pi (página del router). Comprueba que el PC está en la misma red. |
| `! No se pudo abrir /dev/ttyAMA0` | Falta `dtparam=uart0=on` o no reiniciaste (Parte 3.4). Si dice *Permission denied*, falta el grupo `dialout`: repite `sudo usermod -aG dialout $USER` y reinicia. |
| `OSError: [Errno 98] Address already in use` al probar a mano | El servicio ya está corriendo. `sudo systemctl stop seguidor` antes de la prueba manual. |
| `PermissionError` con el puerto 80 al probar a mano | Usa `--puerto 8080` en la prueba manual; el servicio sí tiene permiso para el 80. |
| Enlace **SIN CONEXIÓN** y NeoPixel naranja | TX y RX sin cruzar, GND sin conectar, cable suelto o consola serie activa (Parte 3.4). Mira el log: `journalctl -u seguidor -f`. |
| Las tramas erróneas suben sin parar | Ruido o mal contacto en el enlace: cables más cortos, lejos de los motores, GND común firme. |
| El dashboard no carga | Mismo Wi-Fi que la Pi; `systemctl status seguidor` debe decir *active (running)*. Si la Pi no tiene red conocida, conéctate a `Seguidor-Config` y abre `http://10.42.0.1/`. |
| No aparece la red `Seguidor-Config` | Espera ~45 s tras encender. Mira `journalctl -u seguidor -n 30`: si dice *no se pudo levantar el hotspot*, falta el país Wi-Fi (`raspi-config`) o la regla polkit (Parte 7, paso 2). Si dice *nmcli no encontrado*, la Pi no usa NetworkManager (hace falta Bookworm). |
| La tarjeta Wi-Fi no aparece en el dashboard | El cerebro corre con `--sin-wifi` o sin `nmcli`. |
| **CONECTAR** a una red nueva falla siempre | Contraseña errónea (la Pi la descarta y vuelve al hotspot con el error en rojo) o red de 5 GHz/empresarial no compatible. Con el carrito en marcha los botones están deshabilitados: detenlo primero. |
| **INICIAR** pide calibrar | Falta una calibración correcta (cada una vale para un solo intento). Pulsa **CALIBRAR** y espera al **OK**. |
| **ARRANCAR** sigue deshabilitado | Falta elegir la acción de algún color en el panel. |
| Al pulsar ARRANCAR dice que no arrancó | El enlace no está CONECTADO o la calibración se perdió (se canceló o se usó). Calibra de nuevo. |
| El carrito se para o retrocede sin marca de color | El sensor clasifica el fondo o la línea como ROJO, VERDE o AZUL. Comprueba que **Clasificación** diga **POR REFERENCIAS** y, si no, guarda las cinco referencias (Parte 9.3). Si ya las tiene, vuelve a guardar la de la superficie que se confunde. |
| Las referencias de color desaparecieron, o los colores no hacen nada | Se cambió el **Brillo TCS LED**: al cambiarlo, las referencias se borran solas y, sin ellas, los colores no disparan acciones. Vuelve a guardarlas con el brillo nuevo. |
| El carrito no reacciona a una marca de color | Mira en el dashboard el desvío de la marca: si sale **FUERA**, sube el **Margen de color** o vuelve a guardar su referencia. A velocidad alta la marca tiene que verse en varias lecturas seguidas (cada 100 ms): baja **Lecturas seguidas para confirmar**, haz la marca más larga o prueba con el perfil normal. |
| Sigue habiendo colores falsos (sobre todo VERDE o AZUL) | Mira qué desvío marca la lectura falsa y baja el **Margen de color** por debajo de ese valor (sin dejar fuera las marcas reales), o sube **Lecturas seguidas para confirmar**. |
| La calibración dice **FALLÓ: poco contraste** | La vuelta se completó pero un sensor exterior no vio diferencia entre la línea y el fondo (o el carrito estaba en el aire). Revisa la altura y la sensibilidad de los sensores exteriores (Parte 9.2). |
| Al calibrar, el carrito gira tanto que se sale de la línea | Baja **Velocidad del giro** en *Giro de calibración* (dashboard). Si queda girado unos grados al terminar, es la inercia: prueba una velocidad menor. |
| Una rueda gira hacia atrás | Intercambia los dos cables de ese motor en el driver (Parte 9.4). |
| El carrito se aleja de la línea en vez de corregir | Motores izquierdo/derecho intercambiados, o sensores en orden incorrecto (Partes 9.1 y 9.4). |
| Banner rojo con **BROWNOUT** | Caída de tensión en el ESP32 por los picos de los motores: revisa batería, regulador y masas. |
| La Pi se reinicia cuando arrancan los motores | La Pi comparte regulador con los motores o la fuente es insuficiente (Parte 5, paso 2). |

---

## Referencia

### Pruebas sin hardware

`RaspberryPi5/pruebas/` contiene pruebas que simulan las tramas del ESP32 y comprueban la lógica de `cerebro.py`: calibración, perfiles, polaridad, acciones por color, conteo de segmentos, referencias, margen, interruptor de colores, Wi-Fi y seguridad (pérdida de línea, validación de parámetros, guardado y telemetría del enlace). No necesitan el carrito ni `pyserial`; desde el PC:

```
python RaspberryPi5/pruebas/ejecutar_pruebas.py
```

La lista y los análisis de ruido están en [`PENDIENTES.md`](PENDIENTES.md#cómo-comprobar-cambios-sin-el-carrito).

### Opciones de `cerebro.py`

| Opción | Por defecto | Descripción |
|---|---|---|
| `--serie` | `/dev/ttyAMA0` | Puerto serie del ESP32 |
| `--baudios` | `460800` | Velocidad del enlace (debe coincidir con `BAUDIOS_ENLACE` del ESP32) |
| `--puerto` | `80` | Puerto del dashboard |
| `--config` | `config.json` junto al script | Archivo de parámetros |
| `--sin-wifi` | — | No gestionar el Wi-Fi: sin hotspot ni tarjeta Wi-Fi en el dashboard |

El ESP32 también se puede compilar y subir con `arduino-cli`:
```
arduino-cli compile --fqbn esp32:esp32:esp32s3 ESP32_S3_Esclavo
arduino-cli upload  --fqbn esp32:esp32:esp32s3 -p <COMx> ESP32_S3_Esclavo
```

### Parámetros ajustables

| Parámetro | Rango | Por defecto | Descripción |
|---|---|---|---|
| `kp`, `ki`, `kd` | libre | 20 / 0 / 12 | Constantes del PID |
| `vBase` | 0–255 | 110 | Velocidad base del perfil normal |
| `vMax` | 0–255 | 160 | Velocidad máxima de cada motor en el perfil normal |
| `vBaseRapida` | 0–255 | 200 | Velocidad base del perfil rápido |
| `vMaxRapida` | 0–255 | 255 | Velocidad máxima de cada motor en el perfil rápido |
| `rapido` | sí / no | no | Perfil activo (no = normal, sí = rápido) |
| `balance` | -100 a 100 | 0 | Trim izquierda/derecha |
| `fPwm` | 100–40000 Hz | 500 | Frecuencia PWM de los motores |
| `giros` | sí / no | sí | Activa la detección y toma de las bifurcaciones en Y |
| `vMinima` | 30–255 PWM | 90 | Velocidad al acercarse a una bifurcación Y tras ver su marca; depende de la batería |
| `umbral` | 0–4095 | 2000 | Umbral manual de los sensores exteriores, usado solo mientras no hay calibración |
| `bNeo` | 0–255 | 255 | Brillo del NeoPixel |
| `bTCS` | 0–255 | 255 | Brillo del LED del TCS34725. Cambiarlo borra las referencias de color |
| `colores` | sí / no | sí | Lectura de colores: desactivada, los colores no disparan acciones y no hay que asignarlas para arrancar |
| `margenColor` | 1–100 | 20 | Desvío máximo (± %) de cada canal respecto a la referencia para aceptar un color |
| `confirmColor` | 1–5 | 2 | Lecturas seguidas del mismo color para disparar su acción |
| `intervaloColor` | 20–500 ms | 100 | Tiempo entre lecturas del sensor de color (menos = detecta antes). Se envía al ESP32 con `I,<ms>` |
| `frenoCurva` | 0–100 | 0 | Perfil rápido: PWM que se resta a la base por cada unidad de \|error\| (0 = desactivado). No baja de la base del perfil normal |
| `rectoPerdida` | 0–2000 ms | 300 | Ms que sigue **recto sin corregir** al perder la línea de golpe yendo centrado (p. ej. en una marca de color), a ver si la recupera. 0 = desactivado |
| `perdidaLinea` | 0–5000 ms | 1000 | Ms sin que ningún IR digital vea la línea tras los que el carrito se detiene (0 = desactivado). No cuenta en giros, pausa por color ni reversa |
| `calibVelocidad` | 100–255 | 170 | PWM del giro de calibración (después del golpe de arranque) |
| `calibKick` | 0–300 ms | 150 | Golpe de arranque a la velocidad máxima del perfil rápido al empezar a girar (0 = desactivado) |
| `calibGiroMax` | 2000–30000 ms | 12000 | Tiempo máximo para completar todas las vueltas; si se pasa, la calibración falla |
| `calibVueltas` | 1–5 | 3 | Vueltas completas de 360° que da el carrito al calibrar |
| `calibPasadas` | 1–2 | 2 | Pasadas por la línea que dan una vuelta: 2 = línea delante y detrás del carrito, 1 = solo delante (inicio de pista) |
| `guardarColor` | `FONDO`, `LINEA`, `ROJO`, `VERDE`, `AZUL` | — | Guarda la lectura actual como referencia de esa superficie (solo detenido) |
| `borrarColores` | 1 | — | Borra las referencias de color (solo detenido) |

Parámetros del Wi-Fi (solo en `config.json`, no en el dashboard): `wifiHotspotSsid` (`Seguidor-Config`), `wifiHotspotClave` (`seguidor2026`, cámbiala), `wifiEsperaInicial` (45 s) y `wifiReintento` (120 s). Detalle en [FUNCIONAMIENTO.md, sección 14](RaspberryPi5/FUNCIONAMIENTO.md#14-wi-fi-redes-conocidas-y-hotspot-de-configuración).

### API HTTP

| Ruta | Método | Descripción |
|---|---|---|
| `/` | GET | Dashboard |
| `/estado` | GET | JSON con sensores, color, estado, parámetros y diagnóstico |
| `/wifi/conectar`, `/wifi/reintentar`, `/wifi/olvidar`, `/wifi/escanear` | POST | Órdenes de Wi-Fi con los datos (`ssid`, `clave`) en el cuerpo, no en la URL. 409 con el carrito en marcha |
| `/actualizar?param=valor&...` | POST | Cambia parámetros (query string). `activo=1/0` arranca o detiene el robot (arrancar exige una calibración correcta sin usar y `accionRojo`, `accionVerde` y `accionAzul` con `PERFIL`, `DETENER` o `RETROCEDER`) y `calibrar=1` inicia la calibración; ninguno de los dos se guarda. Con el robot en marcha, un `accionRojo`, `accionVerde` o `accionAzul` distinto de la asignación actual se rechaza con `409` y un mensaje |

### Protocolo serie

Una trama por línea, a 460800 baudios 8N1, con checksum XOR estilo NMEA:

```
<cuerpo>*<XX>\n        Ejemplo: M,120,-80*5B
```

Las tramas con checksum incorrecto se descartan y se cuentan. Las líneas que empiezan por `#` son mensajes de depuración del ESP32.

| Dirección | Trama | Frecuencia | Contenido |
|---|---|---|---|
| ESP32 → Pi | `S,ext0,lat1,cIzq2,centro3,cDer4,lat5,ext6` | 10 ms | Los 7 IR (analógicos 0–4095, digitales 0/1, `1` = línea) |
| ESP32 → Pi | `C,r,g,b,c` | `intervaloColor` (100 ms por defecto) | Valores crudos del TCS34725 |
| ESP32 → Pi | `H,uptime,tcs,errores,causa` | Al arrancar | El ESP32 acaba de reiniciarse |
| ESP32 → Pi | `I,uptime,tcs,errores,causa` | 1 s | Informe de estado |
| Pi → ESP32 | `M,pwmIzq,pwmDer` | Una por cada `S` | Velocidades con signo (±255). Sirve también de latido |
| Pi → ESP32 | `F,hz` | Al conectar o cambiar `fPwm` | Frecuencia PWM de los motores |
| Pi → ESP32 | `L,brillo` | Al conectar o cambiar `bTCS` | Brillo del LED del TCS |
| Pi → ESP32 | `I,ms` | Al conectar o cambiar `intervaloColor` | Intervalo entre lecturas de color (20–500 ms) |
| Pi → ESP32 | `N,r,g,b` | Al cambiar de estado o `bNeo` | Color del NeoPixel |

### LED de estado (NeoPixel)

| Color | Significado |
|---|---|
| 🟠 Naranja | ESP32 arrancando, esperando a la Pi o sin órdenes (failsafe) |
| 🔵 Azul | Calibrando los sensores exteriores |
| 🔴 Rojo | Pi conectada, robot detenido |
| 🟢 Verde | Robot en marcha |

### Diagnóstico

- **Reinicios del ESP32**: el dashboard muestra un banner rojo con la causa (`POWER_ON`, `RESET_EXTERNO`, `CRASH / PANIC`, `WATCHDOG`, `BROWNOUT`…). Un `BROWNOUT` suele indicar caídas de tensión por los picos de corriente de los motores.
- **Tramas erróneas**: es normal que suban unas pocas en cada arranque del ESP32 (su ROM imprime el mensaje de arranque por la misma UART). Si suben de forma continua, revisa el cableado TX/RX/GND y aléjalo de los cables de los motores.
- **Log de la Pi**: `journalctl -u seguidor -f` muestra conexiones, reinicios del ESP32 y pérdidas de enlace.

Más detalles en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).
