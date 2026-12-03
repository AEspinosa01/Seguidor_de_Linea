# Seguidor de Línea PID — Raspberry Pi 5 (cerebro) + ESP32-S3 (actuadores)

Documentación de la versión con dos placas:

- [cerebro.py](cerebro.py) y [dashboard.html](dashboard.html): corren en la **Raspberry Pi 5** y toman **todas** las decisiones.
- [../ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino](../ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino): corre en el **ESP32-S3**, lee los sensores y mueve los actuadores.

La versión autónoma original (todo en el ESP32) sigue intacta en [../ESP32_S3/](../ESP32_S3/) por si hace falta volver a ella.

---

## 1. Reparto de tareas

| Raspberry Pi 5 (cerebro) | ESP32-S3 (esclavo) |
|---|---|
| PID: error, integral, derivada, corrección | Lee los 7 IR cada 10 ms y los envía |
| Trim de motores y límite `velocidadMax` | Lee el TCS34725 cada 100 ms y envía R, G, B y Clear |
| Memoria de bifurcaciones y maniobra de giro | Aplica las velocidades que ordena la Pi (PWM a los motores) |
| Clasificación de color | Aplica la frecuencia PWM, el brillo del LED del TCS y el color del NeoPixel |
| Color del LED de estado | Informa de su causa de reinicio, uptime y errores |
| Dashboard web y persistencia de parámetros | **Failsafe**: para los motores si la Pi deja de mandar órdenes |
| Detección de reinicios del ESP32 y de pérdida de enlace | |

El ESP32 no decide nada sobre el movimiento. Solo tiene dos comportamientos propios, ambos de seguridad: limitar el PWM a 0–255 (límite del hardware) y parar los motores, con el NeoPixel en naranja, si pasan 200 ms sin órdenes de la Pi.

```mermaid
flowchart LR
    subgraph ESP[ESP32-S3]
        S[7 IR + TCS34725] --> TX[Tramas S / C / H / I]
        RX[Órdenes M / F / L / N] --> A[Motores, LED TCS, NeoPixel]
    end
    subgraph PI[Raspberry Pi 5]
        P[cerebro.py<br/>PID, giros, color, LED] --> W[Dashboard :80]
    end
    TX -- UART 460800 --> P
    P -- UART 460800 --> RX
```

---

## 2. Conexionado

### 2.1 Pines del ESP32-S3 (sin cambios)

Todos los sensores y actuadores siguen en los mismos pines que en la versión autónoma.

| Señal | Pin ESP32-S3 | Notas |
|---|---|---|
| IR exterior izquierdo (memoria) | GPIO 1 | Analógico, índice 0 |
| IR lateral izquierdo | GPIO 8 | Digital, índice 1 |
| IR centro-izquierdo | GPIO 18 | Digital, índice 2 |
| IR centro | GPIO 17 | Digital, índice 3 |
| IR centro-derecho | GPIO 16 | Digital, índice 4 |
| IR lateral derecho | GPIO 15 | Digital, índice 5 |
| IR exterior derecho (memoria) | GPIO 2 | Analógico, índice 6 |
| IN1 / IN2 motor izquierdo | GPIO 4 / 5 | Adelante / atrás |
| IN3 / IN4 motor derecho | GPIO 6 / 7 | Adelante / atrás |
| SDA / SCL (TCS34725) | GPIO 11 / 12 | I²C |
| LED del TCS | GPIO 13 | PWM |
| INT del TCS | GPIO 14 | Pull-up, no usado |
| NeoPixel | GPIO 38 (o `PIN_RGB_BUILTIN`) | |

Los IR digitales se siguen leyendo invertidos (`!digitalRead`), así que en el protocolo `1` = línea.

### 2.2 Enlace con la Raspberry Pi

Se usa la **UART0 del ESP32 (`Serial0`) en GPIO 43 (TX) y GPIO 44 (RX)**, cruzada con la UART0 de la Pi. Ambas placas trabajan a 3,3 V, así que se conectan directamente:

| Raspberry Pi 5 | | ESP32-S3 |
|---|:-:|---|
| GPIO 14 / TXD (pin físico 8) | → | GPIO 44 / U0RXD (`PIN_ENLACE_RX`) |
| GPIO 15 / RXD (pin físico 10) | ← | GPIO 43 / U0TXD (`PIN_ENLACE_TX`) |
| GND (pin físico 6) | ↔ | GND |

Hay que tener en cuenta lo siguiente, porque la UART0 también está cableada al conversor USB-serie del DevKit:

- **No conectes el puerto USB marcado "UART" / "COM" del DevKit mientras la Pi está cableada**: el conversor y la Pi pelearían por la línea GPIO 44. Para programar y depurar usa el puerto **"USB"** (USB nativo del S3).
- Con **"USB CDC On Boot: Enabled"** en el Arduino IDE, los mensajes de depuración (`#...`) salen por ese puerto USB nativo a 115200 baudios. Con "Disabled", `Serial` es la misma UART0 y los mensajes viajan por el enlace: la Pi los muestra en su log con el prefijo `[ESP32]`. Las dos opciones funcionan.
- Al encender o reiniciar, el ROM del ESP32 imprime su mensaje de arranque por GPIO 43 a 115200 baudios. La Pi lo recibe como basura y lo descarta, así que es normal que el contador de tramas erróneas de la Pi suba unas pocas unidades en cada arranque del ESP32.

### 2.3 Alimentación

La Raspberry Pi 5 necesita una fuente de **5 V estable de al menos 3 A (ideal 5 A)**. Aliméntala con un regulador buck propio desde la batería, no desde el mismo regulador que sufre los picos de los motores. Las masas de la Pi, el ESP32 y el driver deben estar unidas.

---

## 3. Instalación

### 3.1 ESP32-S3

1. Abre `ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino` en el Arduino IDE (core ESP32 3.x y librería Adafruit TCS34725, igual que antes).
2. Súbelo por el puerto **"USB"** del DevKit (no por el "UART"/"COM", que comparte GPIO 43/44 con la Pi). Si necesitas usar el puerto "UART", desconecta antes el cable de GPIO 44 o apaga la Pi.
3. El NeoPixel queda **naranja** hasta que la Pi tome el control.

El ESP32 ya no usa Wi-Fi ni guarda nada en flash: las credenciales Wi-Fi y la NVS desaparecen de esta placa.

### 3.2 Raspberry Pi 5 (Raspberry Pi OS Bookworm)

1. Activa la UART en GPIO 14/15. Añade al final de `/boot/firmware/config.txt`:
   ```
   dtparam=uart0=on
   ```
   En `sudo raspi-config` → *Interface Options* → *Serial Port*, responde **No** a la consola por serie y **Sí** al hardware serie. Reinicia y comprueba que existe `/dev/ttyAMA0`.
2. Instala pyserial y da permiso al usuario sobre los puertos serie:
   ```
   sudo apt install python3-serial
   sudo usermod -aG dialout $USER
   ```
3. Copia la carpeta `RaspberryPi5/` a la Pi, por ejemplo a `~/seguidor/`, e instala la regla polkit del Wi-Fi (sección 14.3).
4. Prueba manual (el puerto 80 necesita `sudo`; si no, usa otro puerto):
   ```
   python3 ~/seguidor/cerebro.py --puerto 8080
   ```
   Debe aparecer `-> Puerto serie /dev/ttyAMA0 abierto` y, en cuanto el ESP32 habla, `-> ESP32 conectado`. La IP del dashboard se imprime al arrancar.
5. Arranque automático: edita `seguidor.service` (usuario y ruta) y:
   ```
   sudo cp ~/seguidor/seguidor.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now seguidor
   journalctl -u seguidor -f      # ver el log
   ```

Opciones de `cerebro.py`: `--serie` (por defecto `/dev/ttyAMA0`), `--baudios` (460800), `--puerto` (80), `--config` (`config.json` junto al script) y `--sin-wifi` (no gestionar el Wi-Fi, sección 14).

---

## 4. Protocolo serie

Texto plano, una trama por línea, a **460800 baudios 8N1**. Cada trama termina en un checksum estilo NMEA:

```
<cuerpo>*<XX>\n        XX = XOR de todos los bytes del cuerpo, en hexadecimal
```

Ejemplo: `M,120,-80*5B`. Las tramas con checksum incorrecto o mal formadas se descartan y se cuentan (el dashboard muestra los dos contadores). Las líneas que empiezan por `#` son mensajes de depuración del ESP32 y no se interpretan.

### 4.1 ESP32 → Pi

| Trama | Cuándo | Contenido |
|---|---|---|
| `S,ext0,lat1,cIzq2,centro3,cDer4,lat5,ext6` | Cada 10 ms | Los 7 IR, en el mismo orden que `lecturasIR[]`. Analógicos 0–4095, digitales 0/1 |
| `C,r,g,b,c` | Cada 100 ms (si hay TCS) | Valores crudos del TCS34725 |
| `H,uptime,tcs,errores,causa` | Una vez al arrancar | El ESP32 acaba de reiniciarse |
| `I,uptime,tcs,errores,causa` | Cada 1 s | Uptime en s, TCS presente (0/1), tramas malas recibidas y causa del último reinicio |

### 4.2 Pi → ESP32

| Trama | Cuándo | Efecto en el ESP32 |
|---|---|---|
| `M,pwmIzq,pwmDer` | Una por cada trama `S` | Velocidades con signo (negativo = atrás), limitadas a ±255. También sirve de latido del failsafe |
| `F,hz` | Al conectar y al cambiar `fPwm` | Frecuencia PWM de los motores (100–40000) |
| `L,brillo` | Al conectar y al cambiar `bTCS` | Brillo del LED del TCS (0–255) |
| `N,r,g,b` | Al conectar y al cambiar de estado o `bNeo` | Color del NeoPixel |
| `I,ms` | Al conectar y al cambiar `intervaloColor` | Intervalo entre lecturas de color (20–500 ms) |

### 4.3 Ritmo del control

El ESP32 marca el ritmo: cada trama `S` (100 Hz) dispara un paso de control en la Pi, que responde con su `M`. La latencia total, de la lectura de sensores al PWM, es de pocos milisegundos. Si la Pi se retrasa y le llegan varias `S` juntas, todas actualizan el PID pero solo se envía la `M` de la más reciente.

**Telemetría.** Para comprobar que la Pi responde a tiempo, `/estado` trae `enlaceStats` (y el banner superior del dashboard lo muestra), con las cuentas desde el último ARRANCAR (se conservan al PARAR):

| Campo | Significado |
|---|---|
| `tramasS` | Tramas `S` recibidas |
| `tardias` | Veces que pasaron más de 15 ms entre dos `S` (lo normal son 10–11 ms) |
| `muyTardias` | Veces que pasaron más de 50 ms |
| `intervaloMaxMs` | Mayor intervalo entre dos `S` |
| `latenciaMaxMs`, `latenciaMediaMs` | Tiempo, dentro de la Pi, desde que se lee una `S` hasta que su `M` está lista (no incluye el tiempo de escritura en el puerto) |

Si salen `muyTardias` o una latencia de decenas de ms, la Pi no es la que decide a tiempo y hay que mirar la carga (otros procesos, el servidor web, el Wi-Fi).

### 4.4 Conexión, reinicios y pérdida de enlace

- **Al detectar al ESP32** (trama `H`, o la primera `I` si la Pi arrancó después), la Pi deja el robot **detenido** y le envía `F`, `L` y `N`. Hasta entonces el ESP32 usa sus valores de arranque (16000 Hz, LED del TCS a 1).
- **Reinicio del ESP32** (`H`, o uptime menor que el anterior): el robot se detiene, la Pi lo anuncia en su log y el dashboard muestra el banner rojo con la causa.
- **Sin tramas `S` durante 0,5 s**: la Pi da el enlace por perdido y detiene el robot.
- **Sin órdenes `M` durante 200 ms**: el ESP32 para los motores por su cuenta y pone el NeoPixel en naranja. Cuando vuelven las órdenes, recupera el último color que mandó la Pi.

Tras cualquier corte hay que repetir **CALIBRAR → INICIAR → acciones → ARRANCAR** (la calibración solo se puede saltar si no se usó ni se canceló). Con el enlace caído, INICIAR no hace nada.

---

## 5. Control (en la Pi)

`pasoControl()` reproduce el `loop()` original en cada trama `S`:

```mermaid
flowchart TD
    A[Trama S: 7 IR] --> K{¿Calibrando?}
    K -- Sí --> L[Avanzar calibración:<br/>girar y medir mín/máx]
    K -- No --> B{¿Robot activo?}
    B -- No --> Z[M,0,0]
    B -- Sí --> G{¿Giro en curso?}
    G -- Sí --> H[Avanzar maniobra de giro]
    G -- No --> X{¿Acción de color<br/>en curso?}
    X -- Sí --> Y[Detenido o retrocediendo<br/>hasta que acabe el tiempo]
    X -- No --> P{¿Ningún IR digital ve línea<br/>desde hace perdidaLinea ms?}
    P -- Sí --> Q[Detener: motivo PÉRDIDA DE LÍNEA]
    P -- No --> C[Actualizar memoria de giro<br/>con sensores exteriores]
    C --> D{¿Bifurcaciones activas<br/>y ambos laterales en línea?}
    D -- Sí --> E[Iniciar giro]
    D -- No --> F[Calcular error → PID]
    F --> I[Balance + corrección → moverMotores]
```

### 5.0 Parada por pérdida de línea

Si ninguno de los 5 IR digitales ve la línea durante `perdidaLinea` ms (1000 por defecto; `0` lo desactiva), el carrito se detiene y deja el motivo `PÉRDIDA DE LÍNEA` en el dashboard (*Motivo de la última parada*). Antes seguía andando indefinidamente con el último error. Reglas:

- Solo cuenta mientras sigue la línea con el PID: **no cuenta** durante un giro de bifurcación, la pausa por color ni la reversa, y empieza de cero cuando terminan.
- Los sensores exteriores (analógicos) no cuentan como línea.
- Un hueco corto de la pista (menos de `perdidaLinea` ms) no la dispara. Si la pista tiene huecos largos, sube el valor o ponlo en 0.
- Como el resto de paradas, hay que volver a CALIBRAR → INICIAR → ARRANCAR.

`motivoParada` también anota las otras paradas: `PARAR MANUAL`, `ENLACE CON EL ESP32 PERDIDO`, `REINICIO DEL ESP32` y `ERROR DEL PUERTO SERIE`. Se pone a `NINGUNO` en cada ARRANCAR.

### 5.0b Seguir recto un momento al perder la línea

Si de pronto ningún IR digital ve la línea (típico al cruzar una marca de color) y el carrito **iba casi centrado** (|último error| ≤ `RECTO_ERROR_MAX` = 2), `rectoSinLinea()` hace que siga **recto, sin corrección del PID**, durante `rectoPerdida` ms (300 por defecto; `0` lo desactiva). Solo lleva la velocidad base del perfil activo y la compensación de motores (`balance`). Antes, el último error se mantenía y el PID (con su integral acumulada) viraba de golpe hacia ese lado, y el carrito se salía de la línea.

- Si recupera la línea durante ese tiempo, todo sigue normal y la próxima pérdida vuelve a contar.
- Si ya iba **torcido** al perderla (|error| > 2, p. ej. la línea salió por un lado), no va recto: corrige de inmediato hacia el último lado donde la vio, como siempre.
- Pasado `rectoPerdida` ms sin línea, vuelve el comportamiento de siempre (PID hacia el último lado) y, si sigue sin verla, la parada de la sección 5.0 a los `perdidaLinea` ms. Conviene que `rectoPerdida` sea menor que `perdidaLinea`.
- No cuenta durante un giro ni una acción por color.
- El dashboard muestra cuántas veces siguió recto en la carrera (*Veces que siguió recto al perder la línea*; se pone a cero al ARRANCAR).
- **Ajuste en pista:** si aun así se sale en la marca, sube `rectoPerdida` (la marca es más larga que 300 ms a esa velocidad; ej. 500–800). Si sigue recto demasiado y se pasa de una curva, bájalo. No lo subas por encima de `perdidaLinea`.

### 5.1 Cálculo del error

Promedio ponderado de los 5 IR digitales con pesos `-4, -2, 0, +2, +4`. Da un valor entre **-4** y **+4**: negativo = línea a la izquierda.

| Lat. Izq | C. Izq | Centro | C. Der | Lat. Der | Error |
|:-:|:-:|:-:|:-:|:-:|:-:|
| 1 | 0 | 0 | 0 | 0 | -4 |
| 1 | 1 | 0 | 0 | 0 | -3 |
| 0 | 1 | 0 | 0 | 0 | -2 |
| 0 | 1 | 1 | 0 | 0 | -1 |
| 0 | 0 | 1 | 0 | 0 | 0 |
| 0 | 0 | 1 | 1 | 0 | +1 |
| 0 | 0 | 0 | 1 | 0 | +2 |
| 0 | 0 | 0 | 1 | 1 | +3 |
| 0 | 0 | 0 | 0 | 1 | +4 |
| 1 | 1 | 1 | 0 | 0 | -2 |
| 1 | 0 | 0 | 0 | 1 | 0 |
| 0 | 0 | 0 | 0 | 0 | **último error** |

La división trunca hacia 0, igual que la división entera de C, así que los resultados coinciden con la versión autónoma. Al pulsar **INICIAR**, el error, la integral y la derivada se ponen a 0.

### 5.2 Fórmula y motores

```
integral    = constrain(integral + error, -50, 50)   // anti-windup
derivativa  = error - ultimoError
correccion  = Kp·error + Ki·integral + Kd·derivativa

velIzq = (velocidadBase + balance) + correccion
velDer = (velocidadBase - balance) - correccion
```

`moverMotores()` limita cada motor a `±velocidadMax` y el resultado viaja al ESP32 en la trama `M`.

`velocidadBase` y `velocidadMax` son las del **perfil de velocidad activo** (sección 5.2.1).

Ejemplo con los valores por defecto del perfil normal (Kp = 20, Kd = 12, base = 110): con un error de +2 que viene de 0, la corrección es 20·2 + 12·2 = 64. El motor izquierdo va a 174 (limitado a 160) y el derecho a 46.

#### 5.2.1 Perfiles de velocidad

Hay dos perfiles, cada uno con su velocidad base y su velocidad máxima:

| Perfil | Velocidad base | Velocidad máxima |
|---|---|---|
| Normal | `velocidadBase` (`vBase`) | `velocidadMax` (`vMax`) |
| Rápido | `velocidadBaseRapida` (`vBaseRapida`) | `velocidadMaxRapida` (`vMaxRapida`) |

El botón **PERFIL** del dashboard elige el activo (`perfilRapido`, clave `rapido`). La elección se guarda en `config.json` y se aplica al instante, incluso con el carrito en marcha. `velocidadesPerfil()` devuelve la pareja activa, y la usan el PID, `moverMotores()` y la maniobra de giro en las bifurcaciones. Kp, Ki, Kd y el balance son comunes a los dos perfiles.

El giro de calibración (sección 5.5) no usa el perfil activo: gira a `calibVelocidad` (170 por defecto, parámetro propio del dashboard); solo el golpe de arranque usa la velocidad máxima del perfil rápido (`velocidadMaxRapida`).

### 5.3 Bifurcaciones con memoria

Igual que antes:

- Un sensor exterior **por encima de su umbral** guarda la dirección del próximo giro (sobre la marca, los sensores exteriores leen valores altos; en la versión autónoma la comparación era al revés): izquierdo → `-1`, derecho → `+1`. Por defecto es izquierda. La memoria se actualiza siempre que el robot está activo, aunque las bifurcaciones estén desactivadas.
- Cada sensor exterior tiene su propio umbral (`umbralIzq`, `umbralDer`), que fija la calibración (sección 5.5). Antes de la primera calibración correcta los dos usan el umbral manual `umbralGiro`.
- Hay **intersección** cuando los dos laterales digitales ven línea a la vez.

**Estado actual (rama `linea-perdida-recto`).** La bifurcación en Y se toma así (sección 5.3c). El carrito **no usa** la maniobra de giro de las intersecciones (sección 5.4): `GIROS_ACTIVOS` está en `False`, así que `iniciarGiro` / `avanzarGiro` existen pero no se disparan. El botón **DETECCIÓN DE BIFURCACIONES** del dashboard (`giros` / `girosHabilitados`) activa o desactiva todo lo de la Y: detectar y contar, bajar la velocidad al ver la marca y tomar la rama. Desactivado, el carrito solo sigue la línea.

### 5.3b Detector de bifurcaciones en Y

`detectarBifurcacionY()` corre en cada trama `S` (también con el carrito parado, pero no mientras calibra, y solo con la detección activada) y por sí sola **no mueve los motores**: cuenta y avisa de que acaba de encontrar una Y (de eso se encarga la sección 5.3c). Mira los 5 sensores digitales (1 = línea) y busca el momento en que una sola línea se parte en dos:

1. **Tronco:** el sensor central sobre la línea y como mucho 3 sensores activos. Se anota el instante del último tronco visto.
2. **Hueco:** el sensor central **sin** línea, con línea a su izquierda (lateral o central izquierdo) **y** a su derecha (central derecho o lateral). Hay dos niveles: **fuerte** si además los **dos laterales** ven línea (dos líneas separadas por al menos 4 sensores: `1 1 0 1 1`, `1 0 0 0 1`) y **débil** si solo son los vecinos del centro (`0 1 0 1 0`). Una recta, una curva, una T o un cruce (todos los sensores a la vez) no lo producen.
3. **Cuenta una Y** si el hueco aparece menos de `BIF_TRONCO_VENTANA` (0,5 s) después de un tronco y dura seguido: `BIF_CONFIRMACION` (30 ms) si es **fuerte**, o `bifConfirm` ms (parámetro del dashboard, **120** por defecto, 30–500) si es **débil**. El nivel débil necesita más tiempo porque una línea gruesa con el sensor central **parpadeando por las vibraciones** al avanzar lo imita; el fuerte no puede imitarse así.
4. **Una sola vez por Y:** hasta que el hueco desaparezca `BIF_REARME` (1 s) no se arma otra cuenta.

El contador (`conteoBifurcaciones`, en `/estado` como `bifurcaciones`, y el patrón de la última como `bifPatron`) se pone a cero en cada ARRANCAR, se conserva al PARAR y se puede poner a cero con el botón **PONER A CERO** del dashboard (`borrarBifurcaciones=1`). Como cuenta con el carrito parado, se puede **arrastrar a mano sobre la Y** y mirar el contador sin riesgo. Probado en simulación con `prueba_bifurcacion.py`.

**Si en pista cuenta de más** (se «vuelve loco»): sube `bifConfirm` (200–300 ms) en el dashboard; si sigue, mira el recuadro **Últimos eventos** de la tarjeta de bifurcaciones: cada evento dice el instante, si fue fuerte o débil, cuánto duró el hueco y la lectura de los 5 sensores, y con eso se ve qué lo dispara (marca, color, línea gruesa...). **Si no cuenta una Y real:** baja `bifConfirm`. Si cuenta dos veces la misma Y, sube `BIF_REARME`. Mientras prueba, el botón DETECCIÓN DE BIFURCACIONES lo apaga todo.

### 5.3c Cómo toma el carrito la bifurcación en Y

Antes de cada Y hay una **marca negra** en el suelo, a la izquierda o a la derecha, que ven los sensores exteriores (leen por encima de su umbral calibrado; la calibración de la sección 5.5 fija el umbral). La marca decide qué rama tomar:

1. **Marca:** un sensor exterior por encima de su umbral durante `BIF_MARCA_CONFIRMACION` (20 ms). Si lo ven los dos a la vez (una línea que cruza) es ambiguo y se ignora. La marca fija `direccionProximoGiro` (izquierda `-1`, derecha `+1`).
2. **Aproximación:** el carrito **baja a la velocidad mínima** (`vMinima`, PWM, 90 por defecto) sin dejar de seguir la línea con el PID. Nunca sube por encima de la velocidad del perfil. Si pasan `bifAprox` ms (parámetro del dashboard, 500–15000, **3000** por defecto) sin encontrar la Y, olvida la marca y vuelve a la velocidad normal; súbelo si entre la marca y la Y hay mucho tramo.
3. **Y encontrada** (sección 5.3b): toma la rama del lado de la marca. Si no hubo marca, toma la de la **izquierda** (`BIF_DIRECCION_DEFECTO`). No se detiene ni gira en el sitio: durante la rama **ignora los sensores del lado contrario** (los dos de la izquierda para ir a la derecha y al revés) **solo mientras ve las dos ramas** (hay hueco); sin hueco usa todos los sensores, así un falso positivo no deja al carrito medio ciego. El mismo PID lo mete en la rama elegida. Sigue a velocidad mínima mientras gira.
4. **Rama tomada:** cuando la otra rama lleva `BIF_RAMA_SALIDA` (0,15 s) fuera de la vista (o pasan `BIF_RAMA_MAX`, 1,5 s), recupera la velocidad normal y vuelve a "sin marca" (izquierda por defecto para la próxima Y).
5. **Unión de las ramas (circuito):** si las dos ramas corren en paralelo y vuelven a unirse, al llegar a la unión el sensor exterior del lado **contrario** a la rama tomada ve la otra rama y parecería una marca nueva (el carrito bajaría a `vMinima` hasta la siguiente Y y elegiría mal el lado). Por eso, al terminar la rama, **se ignoran las marcas de ese lado contrario** hasta pasar la unión: pasados `BIF_UNION_MIN` (0,5 s, así la cola de la separación no cuenta) basta que el exterior contrario se encienda (unión vista) y vuelva a apagarse; si nunca la ve, a los `BIF_UNION_MAX` (10 s) vuelve a atender las marcas de ese lado. Las marcas del mismo lado de la rama tomada siempre valen. Mientras ignora, el *Estado* dice `SIGUIENDO LA LÍNEA (esperando la unión de las ramas: ignora marcas de la IZQUIERDA)` y el registro de eventos anota `Unión de las ramas vista y superada`.

El dashboard muestra el *Estado*: `SIGUIENDO LA LÍNEA`, `APROXIMANDO A LA Y (marca DERECHA, vel. mínima)`, `TOMANDO LA RAMA DERECHA (marca)` o `DETECCIÓN DESACTIVADA`.

**`vMinima` hay que ajustarlo con la batería:** con la batería cargada puede ir más alto; si el carrito se queda parado o pierde la línea al acercarse, súbelo; si llega a la Y demasiado rápido para girar, bájalo. Se cambia en el dashboard sin reiniciar. Durante la rama el PID usa las mismas ganancias que siempre: si gira poco o se pasa de la rama, el ajuste fino es `Kp` y `vMinima`.

**Probar a mano:** pasa el carrito (parado) por la marca y la Y: el contador sube, pero no baja la velocidad ni toma ramas, porque eso solo ocurre en marcha.

### 5.4 Maniobra de giro (ahora no bloqueante)

La secuencia y los tiempos son los mismos que en `ejecutarGiro()` original:

| Fase | Duración | Motores |
|---|---|---|
| `PARADA` | 100 ms | 0, 0 |
| `AVANCE` | 150 ms | base, base (velocidad base del perfil activo) |
| `CIEGO` | 250 ms | giro sobre sí mismo hacia la dirección guardada |
| `BUSQUEDA` | hasta que el sensor central ve línea (máx. 2 s) | sigue girando |

Al terminar, los motores se detienen, se reinician el error y la integral, y la memoria vuelve a izquierda.

La diferencia es que ahora es una **máquina de estados** que avanza una vez por trama `S`, sin `delay()`. Mientras gira, el dashboard sigue respondiendo y **PARAR cancela el giro al instante**. El sensor central se comprueba cada 10 ms (antes cada 5 ms). Las constantes de tiempo están al principio de `cerebro.py` (`GIRO_PARADA`, `GIRO_AVANCE`, `GIRO_CIEGO`, `GIRO_BUSQUEDA_MAX`).

### 5.5 Calibración de los sensores exteriores

Los sensores exteriores son analógicos y su lectura cambia con la pista, la luz y la altura. Por eso **antes de cada intento** hay que calibrarlos con el botón **CALIBRAR** del dashboard. INICIAR no funciona sin una calibración correcta, y cada calibración sirve para **un solo** INICIAR: después de PARAR hay que volver a calibrar.

**Cómo se hace.** Con el carrito detenido y **sobre la línea**, `iniciarCalibracion()` arranca una máquina de estados no bloqueante (como el giro) que avanza una vez por trama `S`. El carrito da **`calibVueltas` vueltas completas de 360° (3 por defecto) sobre sí mismo, siempre hacia la izquierda** (motor derecho adelante, izquierdo atrás), así los dos sensores exteriores cruzan la línea sí o sí varias veces:

1. Gira a `calibVelocidad` (PWM), con el motor izquierdo hacia atrás y el derecho hacia delante. Los primeros `calibKick` ms (150 por defecto) van a la velocidad máxima del perfil rápido (`velocidadMaxRapida`): es el golpe de arranque que vence la inercia (el motor derecho no arranca con un PWM bajo, pero una vez girando lo mantiene), y después baja a `calibVelocidad`.
2. En cada trama se guardan el mínimo y el máximo de cada sensor exterior.
3. **Cómo sabe que ya dio la vuelta (sin giroscopio).** Con el sensor central: empieza sobre la línea y cada vez que la vuelve a ver (cualquiera de los tres sensores centrales) después de perderla cuenta una **pasada**. Con línea delante y detrás del carrito hay 2 pasadas por vuelta: a los 180° (la ve por detrás) y a los 360° (otra vez delante). Al contar `calibVueltas × calibPasadas` pasadas (6 por defecto) se detiene, justo cuando el sensor central toca el borde de la línea. Una pérdida de menos de `CALIB_REBOTE` (30 ms) es parpadeo del sensor y no cuenta. Como se cuenta con el sensor y no con el reloj, **no depende de cuánto patinen las ruedas**: si patina, tarda más pero da la vuelta.
4. Al terminar las vueltas se evalúa la muestra:
   - Si los **dos** sensores tienen un contraste (máximo − mínimo) de al menos `CALIB_CONTRASTE_MIN`, la calibración es **correcta**: el umbral de cada sensor pasa a ser el punto medio entre su mínimo y su máximo, y se habilita INICIAR.
   - Si no, **falla** con *poco contraste*: se conservan los umbrales anteriores y el dashboard muestra el contraste obtenido. INICIAR sigue bloqueado.
5. **Fallos antes de terminar:** si el sensor central no ve la línea en la primera trama, no gira y dice *el sensor central no ve la línea*. Si pasan `calibGiroMax` ms sin completar las vueltas, se detiene y dice cuántas pasadas contó (por ejemplo `4 de 6`).
6. PARAR, la pérdida del enlace o un reinicio del ESP32 cancelan la calibración.

Durante la calibración el NeoPixel se pone **azul** y el dashboard muestra **CALIBRANDO SENSORES** con el mínimo y el máximo de cada sensor en vivo.

**Requisitos de la posición inicial.** Empieza con el carrito **sobre la línea, en un tramo recto**, con espacio libre alrededor (radio de unos 20 cm, hay que dejar girar al carrito). Evita las intersecciones y las curvas cerradas: más líneas cruzando el círculo del sensor central dan pasadas de más y la vuelta se corta antes.

Parámetros del dashboard (*Giro de calibración*, se guardan en `config.json`):

| Parámetro | Rango | Por defecto | Significado |
|---|---|---|---|
| `calibVelocidad` | 100–255 | 170 | PWM del giro tras el golpe de arranque. Si va muy rápido, bájalo; si el carrito se queda parado a mitad de giro, súbelo |
| `calibKick` | 0–300 ms | 150 | Golpe de arranque a `velocidadMaxRapida` al empezar a girar, luego `calibVelocidad`. Si el motor derecho no arranca, súbelo; 0 = sin golpe |
| `calibGiroMax` | 2000–30000 ms | 12000 | Tiempo máximo para completar todas las vueltas; si se pasa, la calibración falla |
| `calibVueltas` | 1–5 | 3 | Vueltas completas de 360° del giro de calibración |
| `calibPasadas` | 1–2 | 2 | Pasadas por la línea que dan una vuelta completa: **2** si hay línea delante y detrás del carrito, **1** si la línea solo sigue hacia delante (inicio de pista) |

Si `calibPasadas` no coincide con la pista el resultado es predecible: con **2** y línea solo delante, da **el doble de vueltas** (6 en vez de 3; la medición sigue siendo correcta, solo tarda más y puede cortarse por `calibGiroMax`); con **1** y línea también detrás, da solo **la mitad** (a 3 pasadas = 1,5 vueltas) y queda mirando hacia atrás.

Constantes, al principio de `cerebro.py`:

| Constante | Valor | Significado |
|---|---|---|
| `CALIB_CONTRASTE_MIN` | 600 | Diferencia mínima máximo − mínimo de cada sensor (cuentas del ADC) |
| `CALIB_REBOTE` | 0,030 s | Tiempo sin ver la línea para que volver a verla cuente como una pasada |

(`CALIB_GIRO_MAX`, `CALIB_PASADAS` y `CALIB_VUELTAS` son solo los valores por defecto de los parámetros del dashboard.)

**Cómo ajustar el giro en pista.** El dashboard muestra, en el recuadro de calibración, *Último giro de calibración*: lo que tardó la vuelta y el contraste de cada sensor. Con eso:
- **Da la vuelta, termina en OK y queda casi donde empezó**: no toques nada.
- **Patina y tarda mucho** (más de 9–10 s para las 3 vueltas): prueba `calibKick` 100–200 ms con `calibVelocidad` más baja, para que arranque fuerte y luego no patine. Sube `calibGiroMax` si se corta por tiempo.
- **FALLÓ por poco contraste**: la vuelta se completó pero algún sensor exterior no vio diferencia entre la línea y el fondo. Revisa la altura y la sensibilidad de esos sensores.
- **FALLÓ: no completó las vueltas**: el mensaje dice cuántas pasadas contó. `0 de 6` suele ser que el carrito no está sobre la línea o gira muy poco (sube `calibVelocidad` o `calibKick`); `3 de 6` (la mitad), que solo hay línea delante (pon `calibPasadas` en 1).
- **Se sale de la línea o termina girado**: baja `calibVelocidad`; si termina girado unos grados, es la inercia: prueba una velocidad menor.
Los cambios del dashboard valen al momento, sin reiniciar el servicio.

Los umbrales calibrados no se guardan en `config.json`: tras reiniciar la Pi hay que calibrar de nuevo, como antes de cualquier intento.

### 5.6 Acciones por color

Con el carrito en marcha, cuando el sensor de color (sección 6) detecta **ROJO**, **VERDE** o **AZUL**, el carrito ejecuta la acción asignada a ese color:

| Acción (clave) | Qué hace |
|---|---|
| `PERFIL` | Cambia entre el perfil normal y el rápido (sección 5.2.1) y sigue la línea sin parar |
| `DETENER` | Para los motores 5 s (`ACCION_PAUSA`) y luego sigue la línea |
| `RETROCEDER` | Va marcha atrás en línea recta 1,5 s (`ACCION_RETROCESO`) **siempre a la velocidad base del perfil normal** (o `velReversa` si se fijó), con el balance más `balanceReversa` aplicados, aunque el carrito vaya en el perfil rápido. Sin PID: con el arreglo IR ~15 cm delante del eje, corregir con él en reversa es inestable (ver abajo). Al terminar sigue la línea con el perfil que llevaba (rápido o normal) |

**Asignación antes de cada intento.** El flujo de arranque es **CALIBRAR → INICIAR → elegir acciones → ARRANCAR**:

1. **INICIAR** (con la calibración en OK) ya no arranca el carrito: abre un panel con un desplegable por color, los tres vacíos.
2. Cada color admite cualquiera de las tres acciones, y varios colores pueden tener la misma.
3. Cuando los tres colores tienen acción se habilita **ARRANCAR**, que es el botón que pone el carrito en marcha. **CANCELAR** cierra el panel sin arrancar.
4. La Pi también lo comprueba: `activo=1` solo arranca si llegan `accionRojo`, `accionVerde` y `accionAzul` con una acción válida, además del enlace y la calibración. Las acciones no se guardan en `config.json`: se eligen en cada intento.

**Cuándo se dispara una acción** (`procesarColorAccion()`, con cada trama `C`, es decir, cada 100 ms):

- Solo con la **lectura de colores activada** (botón **LECTURA DE COLORES** del dashboard, parámetro `colores`, guardado en `config.json`). Desactivada, el sensor se sigue leyendo y mostrando, pero ningún color dispara acciones. INICIAR no pide asignar acciones y ARRANCAR se habilita directamente. Se puede cambiar en marcha: al desactivarla, la acción en curso termina, pero no se disparan nuevas.
- Solo con la clasificación por referencias activa (las cinco guardadas, sección 6.1).
- Solo si la lectura está dentro del margen de su color y se repite en `confirmColor` lecturas seguidas (sección 6.1).
- Solo con el robot en marcha, y no durante un giro de bifurcación ni durante otra acción. Si al terminar el giro o la acción el carrito sigue sobre el color, se dispara entonces.
- Cada marca dispara **una sola vez**: después de disparar, ese color queda bloqueado hasta que pasan `COLOR_REARME` (0,5 s) sin verlo. Así el carrito no repite la acción mientras está parado encima de la marca o si la lectura parpadea al cruzarla. El bloqueo no se libera mientras dura la acción, y el conteo de `COLOR_REARME` se reinicia cuando la acción termina.
- Tras **RETROCEDER**, el carrito vuelve hacia delante y pasa otra vez por la marca que provocó el retroceso. Esa pasada se ignora (`colorIgnorarUnaVez`) para no entrar en un bucle de retrocesos. La siguiente marca de ese color sí dispara.

**Perfil cambiado por color.** La acción `PERFIL` no modifica el perfil elegido en el dashboard ni `config.json`: invierte el perfil solo durante esa carrera (`perfilCambiadoPorColor`, que lee `perfilActivoRapido()`). Al parar, el carrito vuelve al perfil elegido. Durante la carrera, el botón PERFIL muestra el perfil en uso (`→ POR COLOR: …`).

**Cancelación.** PARAR, la pérdida del enlace o un reinicio del ESP32 cancelan la acción en curso y el cambio de perfil por color.

Al terminar DETENER o RETROCEDER, el PID se reanuda con el error y la integral a cero, como tras un giro. Durante la acción no se actualiza la memoria de bifurcaciones ni se detectan intersecciones.

Durante la acción, el estado del dashboard muestra **DETENIDO POR COLOR (5 s)** o **RETROCEDIENDO POR COLOR (1,5 s)**, y el recuadro de acciones muestra la asignación de la carrera y la última acción ejecutada. Las constantes `ACCION_*` y `COLOR_REARME` están al principio de `cerebro.py`.

#### Conteo de segmentos de color

`conteoColores` (`{"ROJO": n, "VERDE": n, "AZUL": n}`) cuenta los segmentos encontrados en la carrera y el dashboard lo muestra en la tarjeta **Segmentos de color encontrados**, que se refresca cada 500 ms.

- Suma 1 en el mismo punto en que se bloquea el color (sección anterior): una marca suma **una sola vez**, aunque el carrito pare encima, la lectura se repita o parpadee en el borde. No suma si falta alguna condición para disparar (referencias, margen, confirmación, robot en marcha, lectura de colores activada).
- Cuenta aunque la acción asignada sea `PERFIL`, `DETENER` o `RETROCEDER`, porque cuenta la marca y no la acción.
- Tras **RETROCEDER**, si el sensor sale de la marca 0,5 s o más y vuelve a entrar, esa reentrada **suma otra vez** (la acción sí se ignora). Si la ve de nuevo antes de que pasen 0,5 s desde que terminó el retroceso, se considera la misma pasada y no suma.
- Se pone a cero en cada **ARRANCAR** y se **conserva al PARAR**, para poder leerlo con el carrito detenido. No se guarda en `config.json`.

#### Cambiar la asignación color-acción en marcha

La relación color-acción solo se puede cambiar con el carrito detenido. Con el carrito en marcha el panel **Acción para cada color** sigue visible, con la asignación de la carrera y sin los botones ARRANCAR ni CANCELAR. Si se elige otra acción en un desplegable, la Pi **rechaza el cambio**: `actualizar()` devuelve un mensaje, el servidor responde **HTTP 409** con ese texto y el dashboard lo muestra en un recuadro rojo durante 8 s y devuelve el desplegable a la acción vigente. Cualquier parámetro `accionRojo`, `accionVerde` o `accionAzul` que difiera de la asignación actual se rechaza con el robot activo (también si llega junto a `activo=1`). Repetir la misma asignación no es un cambio y no da error.

---

## 6. Sensor de color

El ESP32 lee los registros del TCS34725 con `tcs.read16()` cada 100 ms (sin la espera de 25 ms de `getRawData()`) y envía los valores crudos. La Pi los clasifica con `identificarColor()`, con los mismos umbrales que antes:

| Condición | Resultado |
|---|---|
| C < 150 | `OSCURO / NEGRO` |
| C > 9800 | `SATURADO (BAJAR LED)` |
| R/(R+G+B) > 0.42 y G/(R+G+B) < 0.35 | `ROJO` |
| G > B por más de 0.05 (normalizado) | `VERDE` |
| B normalizado > 0.32 | `AZUL` |
| Resto | `BLANCO / OTRO` |

Solo los resultados `ROJO`, `VERDE` y `AZUL` disparan acciones (sección 5.6); el resto solo se muestra en el dashboard.

Estos umbrales fijos fallan con algunas pistas y brillos del LED. Por ejemplo, con el LED a 255 un fondo blanco puede salir **ROJO** (su R normalizado supera 0,42), y un blanco neutro sale **AZUL**. Por eso existe la clasificación por referencias (sección 6.1), que es la que debe usarse en carrera.

### 6.1 Clasificación por referencias

Desde el dashboard se guarda una lectura de referencia de cinco superficies de la pista:

| Referencia | Resultado al clasificar |
|---|---|
| `FONDO` | `BLANCO / OTRO` |
| `LINEA` | `OSCURO / NEGRO` |
| `ROJO`, `VERDE`, `AZUL` | `ROJO`, `VERDE`, `AZUL` |

**Guardar.** Con el carrito detenido, se pone el sensor sobre la superficie y se pulsa su botón. La Pi guarda el promedio de las últimas `MUESTRAS_REFERENCIA` (5) lecturas, es decir, de los últimos 0,5 s. Las referencias se guardan en `config.json` y se conservan entre reinicios.

**Clasificar.** Con las **cinco** referencias guardadas, `clasificarColor()` compara cada lectura con todas y devuelve la más parecida. La distancia combina dos rasgos:
- **Tono**: R, G y B como fracción de su suma.
- **Brillo**: CLEAR dividido entre el CLEAR del fondo.

```
distancia = PESO_TONO · (ΔR² + ΔG² + ΔB²)  +  Δbrillo²      (PESO_TONO = 10)
```

El tono pesa más para que los bordes entre línea y fondo (grises, con el mismo tono que el fondo) se clasifiquen como fondo o línea y no como un color.

Con pocas cuentas, como sobre la línea negra, el tono es casi puro ruido. Por eso su peso baja en proporción al brillo cuando la lectura es más oscura que el color de referencia más oscuro, y en ese caso decide sobre todo el brillo. Esto evita que el ruido sobre la línea se lea como un color.

Una lectura con CLEAR > 9800 sigue saliendo `SATURADO (BAJAR LED)`.

**Margen de error de los colores de acción.** El vecino más cercano siempre elige una de las cinco referencias, aunque la lectura se parezca poco a todas (bordes, transiciones, sombras). Por eso, si la más cercana es ROJO, VERDE o AZUL, además se comprueba que la lectura esté **dentro del margen de esa referencia**:

```
desvío de cada canal = |lectura − referencia| / max(referencia, CUENTAS_MIN_DESVIO) · 100
se acepta si el desvío de R, G, B y CLEAR es ≤ margenColor (por defecto 20 %)
```

- Si algún canal se sale, el resultado es `OTRO (FUERA DE MARGEN)` y no dispara nada.
- `CUENTAS_MIN_DESVIO` (20) evita que en un canal de muy pocas cuentas unas pocas de ruido parezcan un desvío enorme.
- El fondo y la línea no se comprueban, porque no disparan acciones.

En una simulación con mezclas al azar de las cinco superficies, el margen del 20 % redujo de 5771 a 966 (de 20 000) las lecturas tomadas como color. Las que quedan son casi puro color.

La tarjeta del sensor de color muestra, en cada lectura, el **color más parecido** y su **desvío** frente al margen (`DENTRO` / `FUERA`), para ajustar el margen con datos reales.

**Confirmación.** Además, un color tiene que salir en `confirmColor` lecturas **seguidas** (por defecto 2, es decir, unos 200 ms sobre la marca) para disparar su acción (sección 5.6). Un pico aislado no basta. Con 1 se vuelve al comportamiento anterior.

**Ajuste desde el dashboard** (*Margen de color* y *Lecturas seguidas para confirmar*, guardados en `config.json`):
- Si hay **lecturas falsas**, baja el margen o sube las lecturas.
- Si una **marca real no se detecta**, mira su desvío sobre la marca y sube el margen justo por encima. Si el carrito pasa demasiado rápido para ver la marca varias veces seguidas, baja las lecturas.

**Ganancia del sensor: 16x.** El ESP32 configura el TCS34725 con integración de 24 ms (máximo 10240 cuentas) y ganancia **16x**.

Con la ganancia anterior, 4x, y el LED a 255, las lecturas eran muy bajas:

| Superficie | R | G | B | CLEAR |
|---|---|---|---|---|
| Fondo blanco | 343 | 218 | 168 | 727 |
| Línea negra | 33 | 22 | 18 | 60 |
| Rojo | 280 | 52 | 55 | 353 |
| Verde | 60 | 85 | 45 | 184 |
| Azul | 55 | 81 | 92 | 213 |

Con tan pocas cuentas, unas pocas de ruido bastaban para leer el fondo o la línea como un color. Con 16x las lecturas son unas 4 veces mayores (el blanco, unas 2900 de CLEAR, lejos de la saturación). En la simulación con estos valores, un ruido de ±8 cuentas daba 79 lecturas falsas de cada 15 000 con 4x y ninguna con 16x.

**Las referencias dependen de la ganancia.** `VERSION_REFERENCIAS` (en `cerebro.py`) identifica la configuración del sensor con la que se tomaron, y se guarda en `config.json` como `versionReferencias`. Al arrancar se descartan las referencias de otra versión o sin versión (las de 4x). Si se vuelve a cambiar la ganancia o el tiempo de integración en el ESP32, hay que subir `VERSION_REFERENCIAS`.

**Sin las cinco referencias** se usa `identificarColor()` con los umbrales fijos de la tabla anterior, y los colores **no disparan acciones** (sección 5.6), porque esa clasificación confunde el fondo blanco con ROJO. El dashboard indica cuáles faltan y lo avisa en el panel de acciones.

**Al cambiar el brillo del LED del TCS** (`bTCS`) las referencias se borran solas, porque se tomaron con otra luz. Guardar ajustes sin cambiar ese brillo no las borra. También se pueden borrar con **BORRAR REFERENCIAS**. Si cambias de pista o de altura del sensor, vuelve a guardarlas.

---

## 7. Dashboard web

Se abre en `http://<IP-de-la-Pi>/`. Es el mismo panel que antes; consulta el estado cada 500 ms. Novedades:

- **Enlace ESP32**: CONECTADO / SIN CONEXIÓN.
- **Uptime de la Pi** y **contadores de tramas erróneas** (las que recibió la Pi / las que recibió el ESP32).
- El estado muestra **GIRANDO EN BIFURCACIÓN** durante la maniobra.
- Botón **PERFIL** (NORMAL / RÁPIDO) con la base y la máxima del perfil activo, y dos grupos de campos de velocidad, uno por perfil (sección 5.2.1).
- Botón **CALIBRAR SENSORES EXTERIORES** y recuadro con el resultado de la calibración y el mínimo, máximo y umbral de cada sensor exterior (sección 5.5). El estado muestra **CALIBRANDO SENSORES** mientras dura.
- Los recuadros MEM. IZQ y MEM. DER se iluminan según el umbral propio de cada sensor.
- En la tarjeta del sensor de color: botones **FONDO**, **LÍNEA**, **ROJO**, **VERDE** y **AZUL** para guardar referencias, **BORRAR REFERENCIAS**, el modo de clasificación (por referencias o automática, con las que faltan) y los valores guardados (sección 6.1).
- **INICIAR** abre el panel **Acción para cada color** con un desplegable por color y los botones **ARRANCAR** (se habilita con los tres colores asignados) y **CANCELAR**. Un recuadro muestra las acciones de la carrera y la última ejecutada, y el estado indica **DETENIDO POR COLOR** o **RETROCEDIENDO POR COLOR** (sección 5.6).
- El banner rojo de reinicio se refiere al ESP32 (su uptime bajó).
- Tarjeta **Wi-Fi de la Raspberry Pi**: estado de la red, conectar a una red nueva, reintentar las conocidas y olvidar redes (sección 14).

### 7.1 Endpoints HTTP

| Ruta | Método | Descripción |
|---|---|---|
| `/` | GET | Página del dashboard (`dashboard.html`) |
| `/estado` | GET | JSON con sensores, color, estado, parámetros y diagnóstico |
| `/actualizar` | POST | Cambia parámetros pasados como query string. Responde `200 OK`, o `409` con el motivo si rechaza un cambio de la asignación color-acción con el robot en marcha |
| `/wifi/conectar`, `/wifi/reintentar`, `/wifi/olvidar`, `/wifi/escanear` | POST | Órdenes de Wi-Fi, con los datos en el cuerpo (sección 14.5) |

Parámetros de `/actualizar` (los mismos que antes):

| Parámetro | Efecto | ¿Se guarda? |
|---|---|---|
| `activo` (0/1) | Arranca o detiene el robot y cambia el LED. Para arrancar (`1`) hacen falta el enlace, una calibración correcta pendiente de usar, que la Pi no esté cambiando de red (sección 14) y los tres parámetros `accionRojo`, `accionVerde` y `accionAzul`. `0` también cancela una calibración o una acción de color en curso | No |
| `colores` (0/1) | Activa o desactiva la lectura de colores (las acciones por color). Desactivada, `activo=1` no exige `accionRojo` / `accionVerde` / `accionAzul` | Sí |
| `margenColor` | Desvío máximo (± %) de cada canal respecto a la referencia para aceptar un color de acción (1–100) | Sí |
| `confirmColor` | Lecturas seguidas del mismo color para disparar su acción (1–5) | Sí |
| `intervaloColor` | Milisegundos entre lecturas del sensor de color (20–500); se envía al ESP32 con `I,<ms>` | Sí |
| `frenoCurva` | Perfil rápido: PWM que se resta a la base por cada unidad de \|error\| (0–100; 0 = desactivado). No baja de la base del perfil normal | Sí |
| `perdidaLinea` | Milisegundos sin ver la línea tras los que el carrito se detiene (0–5000; 0 = desactivado, sección 5.0) | Sí |
| `rectoPerdida` | Milisegundos que sigue recto sin corregir al perder la línea yendo centrado (0–2000; 0 = desactivado, sección 5.0b) | Sí |
| `calibVelocidad`, `calibKick`, `calibGiroMax`, `calibPasadas`, `calibVueltas` | Giro de calibración: PWM del giro (100–255), ms de golpe de arranque a la velocidad máxima del perfil rápido (0–300; 0 = off), tiempo máximo (2000–30000 ms), pasadas por la línea por vuelta (1–2) y número de vueltas (1–5). Sección 5.5 | Sí |
| `guardarColor` | Guarda la lectura actual (promedio de 0,5 s) como referencia: `FONDO`, `LINEA`, `ROJO`, `VERDE` o `AZUL`. Solo con el robot detenido | Sí |
| `borrarColores` (1) | Borra las referencias de color. Solo con el robot detenido | Sí |
| `accionRojo`, `accionVerde`, `accionAzul` | Acción de cada color para la carrera que arranca: `PERFIL`, `DETENER` o `RETROCEDER`. Solo se leen junto con `activo=1` | No |
| `calibrar` (1) | Inicia la calibración de los sensores exteriores (solo con enlace y el robot detenido) | No |
| `giros` (0/1) | Activa o desactiva la detección y toma de bifurcaciones en Y (botón DETECCIÓN DE BIFURCACIONES; activada por defecto) | Sí |
| `bifConfirm` | Milisegundos que debe durar un hueco débil para contar una Y (30–500, 120 por defecto; sección 5.3b) | Sí |
| `vMinima` | PWM al acercarse a una bifurcación Y tras ver la marca (30–255, 90 por defecto; sección 5.3c) | Sí |
| `bifAprox` | Milisegundos máximos a velocidad mínima tras la marca si no llega la Y (500–15000, 3000 por defecto; sección 5.3c) | Sí |
| `balanceReversa` | Trim extra izquierda/derecha solo al retroceder, se suma a `balance` (−100 a 100, 0 por defecto). Positivo: la rueda izquierda retrocede más y la parte delantera gira a la izquierda | Sí |
| `velReversa` | PWM al retroceder (0 = la base del perfil normal; 1–255) | Sí |
| `borrarBifurcaciones` (1) | Pone a cero el contador de bifurcaciones en Y | No |
| `umbral` | Umbral manual de los sensores analógicos, usado solo mientras no hay calibración | Sí |
| `kp`, `ki`, `kd` | Constantes del PID | Sí |
| `vBase`, `vMax` | Velocidad base y máxima del perfil normal (0–255) | Sí |
| `vBaseRapida`, `vMaxRapida` | Velocidad base y máxima del perfil rápido (0–255) | Sí |
| `rapido` (0/1) | Perfil activo: 0 normal, 1 rápido | Sí |
| `balance` | Trim izquierda/derecha | Sí |
| `fPwm` | Frecuencia PWM de los motores (se envía al ESP32 al momento) | Sí |
| `bNeo` | Brillo del NeoPixel (0–255) | Sí |
| `bTCS` | Brillo del LED del TCS (0–255, se envía al ESP32 al momento) | Sí |

Los valores fuera de rango se recortan igual que antes: `umbral` 0–4095, `vBase`, `vMax`, `vBaseRapida` y `vMaxRapida` 0–255, `balance` -100 a 100, `fPwm` 100–40000 Hz y los brillos 0–255. Kp, Ki y Kd no tienen límite. Un valor **vacío o sin número al principio se rechaza entero** (respuesta `409` con los parámetros afectados, sin aplicar ni guardar nada); antes valía 0 y un campo vacío del dashboard dejaba `kp` o `vBase` en 0 guardado. Un texto que empieza con un número se lee como hacía `toInt()` / `toFloat()` (`2.5abc` vale 2,5).

`/estado` devuelve los mismos campos que antes más `enlace`, `girando`, `tcs`, `tramasMalasPi`, `tramasMalasESP` y `uptimePi`, y los de la calibración: `calibrando`, `calibrado` (hay una calibración correcta sin usar), `resultadoCalib`, `calib` (`minIzq`, `maxIzq`, `minDer`, `maxDer`), `umbralIzq` y `umbralDer` (umbrales en uso); y los de las acciones por color: `acciones` (acción de cada color en la carrera), `accionEnCurso` (`DETENER`, `RETROCEDER` o `null`), `ultimaAccion` y `perfilActivoRapido` (perfil en uso, incluido el cambio por color); y `coloresRef` (referencias guardadas), `clasificacionPorReferencias`, `colores`, `margenColor`, `confirmColor`, `colorMasParecido` y `desvioColor` (desvío en % de la última lectura respecto a ese color). `perdidaLinea`, `motivoParada` y `enlaceStats` se describen en las secciones 5.0 y 4.3; `calibVelocidad`, `calibKick`, `calibGiroMax`, `calibPasadas`, `calibVueltas` y `calibDetalle` (resumen del último giro de calibración) en la 5.5. `uptime` y `causaRst` son los del ESP32. El campo `wifi` se describe en la sección 14.5.

---

## 8. Persistencia (`config.json`)

Los parámetros se guardan en `config.json`, junto a `cerebro.py`, cada vez que llega un cambio por `/actualizar` (salvo `activo`). La escritura es atómica, así que un corte de corriente no deja el archivo corrupto, y se hace **fuera del lock** del cerebro (una escritura lenta en la SD no retrasa las órdenes de motor); si dos guardados se cruzan, el más viejo nunca pisa al más nuevo. El robot **siempre arranca detenido**.

Valores por defecto (primer arranque o archivo borrado), los mismos que tenía la NVS:

| Clave | Valor por defecto |
|---|---|
| `kp` | 20.0 |
| `ki` | 0.0 |
| `kd` | 12.0 |
| `vBase` | 110 |
| `vMax` | 160 |
| `vBaseRapida` | 200 |
| `vMaxRapida` | 255 |
| `rapido` | false (perfil normal) |
| `balance` | 0 |
| `fPwm` | 500 Hz |
| `giros` | true |
| `vMinima` | 90 |
| `bifConfirm` | 120 (ms) |
| `bifAprox` | 3000 (ms) |
| `balanceReversa` | 0 |
| `velReversa` | 0 (= base del perfil normal) |
| `umbral` | 2000 |
| `bNeo` | 255 |
| `bTCS` | 255 (antes 180) |
| `coloresRef` | `{}` (sin referencias: los colores no disparan acciones hasta guardarlas, sección 6.1) |
| `colores` | true (lectura de colores activada) |
| `margenColor` | 20 (%) |
| `confirmColor` | 2 (lecturas) |
| `intervaloColor` | 100 (ms) |
| `frenoCurva` | 0 (desactivado) |
| `perdidaLinea` | 1000 (ms; 0 = desactivado) |
| `rectoPerdida` | 300 (ms; 0 = desactivado) |
| `calibVelocidad` | 170 |
| `calibKick` | 150 (ms; 0 = desactivado) |
| `calibGiroMax` | 12000 (ms) |
| `calibPasadas` | 2 |
| `calibVueltas` | 3 |

Los parámetros que había guardados en la NVS del ESP32 **no se migran solos**. Si tenías un ajuste fino, cópialo desde el dashboard antiguo antes de reprogramar el ESP32, o escríbelo en el dashboard nuevo.

> Como en la versión original, los valores iniciales de las variables en `Cerebro.__init__` (por ejemplo `velocidadBase = 170`) **no se usan**: `cargarParametros()` los reemplaza al arrancar.

---

## 9. LED de estado (NeoPixel)

| Color | Significado |
|---|---|
| 🟠 Naranja | ESP32 arrancando, esperando a la Pi o sin órdenes de la Pi (failsafe) |
| 🔵 Azul | Calibrando los sensores exteriores |
| 🔴 Rojo | Pi conectada, robot detenido |
| 🟢 Verde | Robot corriendo |

---

## 10. Diagnóstico

**Reinicios del ESP32:** `obtenerCausaReinicio()` sigue en el ESP32 y la causa llega a la Pi en las tramas `H` / `I`.

| Causa | Interpretación habitual |
|---|---|
| `POWER_ON` | Encendido normal |
| `RESET_EXTERNO` | Se pulsó el botón EN/RST |
| `RESET_SOFTWARE` | Reinicio pedido por código |
| `CRASH / PANIC` | Error de ejecución en el ESP32 |
| `WATCHDOG_INT` / `WATCHDOG_TASK` | Algo bloqueó el ESP32 demasiado tiempo |
| `BROWNOUT` | **Caída de tensión**, normalmente por picos de corriente de los motores |

**Enlace:** unas pocas tramas erróneas en la Pi al arrancar el ESP32 son normales (mensaje del ROM por GPIO 43). Si los contadores suben de forma continua, revisa el cableado TX/RX/GND, acorta los cables o aléjalos de los cables de los motores. También puedes bajar `BAUDIOS_ENLACE` en las dos placas; tienen que coincidir.

**Log de la Pi:** `journalctl -u seguidor -f` muestra las conexiones, los reinicios del ESP32 y las pérdidas de enlace.

---

## 11. Guía rápida de ajuste

1. Con el robot **detenido**, pásalo sobre la línea y comprueba en el dashboard que cada sensor se enciende donde corresponde.
2. Con el carrito centrado sobre la línea, pulsa **CALIBRAR** y comprueba que termina en **OK**. Si falla, mira el mensaje y los ajustes de *Giro de calibración* (sección 5.5). Repite la calibración antes de cada INICIAR.
3. Empieza con `Ki = 0` y `Kd = 0`. Sube **Kp** hasta que el robot siga la línea aunque oscile.
4. Sube **Kd** para reducir la oscilación.
5. Usa **Ki** solo si el robot queda siempre desplazado hacia un lado. Normalmente basta con el **balance**.
6. Ve subiendo **vBase** y vuelve a ajustar el PID. Deja **vMax** con margen por encima de vBase para que el PID pueda corregir. Ten en cuenta que el carrito necesita unos **180 de PWM** para vencer la inercia.
7. Ajusta el perfil normal primero. Después cambia a **PERFIL: RÁPIDO** y ajusta su base y su máxima. Kp, Ki y Kd son comunes, así que el PID debe funcionar en los dos perfiles.

---

## 12. Diferencias con la versión autónoma

| Antes (solo ESP32) | Ahora (Pi 5 + ESP32) |
|---|---|
| El giro bloqueaba ~2,5 s: sin dashboard ni PARAR | El giro no bloquea: PARAR funciona siempre |
| Wi-Fi y credenciales en el ESP32 | La red la gestiona la Pi (redes conocidas o hotspot `Seguidor-Config`, sección 14); el ESP32 no usa Wi-Fi |
| Parámetros en NVS | Parámetros en `config.json` en la Pi |
| `setup()` bloqueado hasta tener Wi-Fi | El ESP32 arranca sin red; la Pi reintenta el puerto serie sola |
| Sin protección si algo se colgaba | Failsafe de 200 ms en el ESP32 y detención por pérdida de enlace en la Pi |
| Sensor central del giro leído cada 5 ms | Cada 10 ms |
| LED del TCS a la frecuencia PWM guardada | LED del TCS a 16000 Hz (el valor de arranque de `frecuenciaPWM`); `fPwm` sigue afectando solo a los motores |

---

## 13. Limitaciones y observaciones

- **El control depende del enlace**: un cable suelto detiene el robot (a propósito). Fija bien los tres cables de la UART.
- **Linux no es tiempo real**: la Pi responde a 100 Hz sin problema, pero un pico de carga muy alto podría retrasar alguna orden. El failsafe de 200 ms cubre el peor caso.
- **El pin INT del TCS** sigue configurado pero sin uso: el sensor se lee por sondeo cada 100 ms.
- **El color se lee cada 100 ms**: a velocidad alta, una marca de color estrecha puede pasar entre dos lecturas y no detectarse. Si ocurre, haz las marcas más largas o baja `INTERVALO_RGB` en el ESP32 (no menos de unos 30 ms, por el tiempo de integración de 24 ms del TCS34725; requiere reprogramarlo).
- **Retroceso en línea recta**: RETROCEDER no sigue la línea marcha atrás, así que en una curva el carrito puede salirse de ella. Con los sensores delante del eje, la reversa con realimentación del arreglo IR es inestable (cualquier signo y ganancia: un cero en el semiplano derecho en |velocidad|/distancia al eje, ≈ 1,7 1/s, y 5 sensores digitales no dan el rumbo), por eso solo se compensa la deriva constante con `balanceReversa` y `velReversa`; mantener la línea de verdad pediría un giroscopio. Sirve para la deriva siempre hacia el mismo lado, no para zigzag.
- **Intersecciones con bifurcaciones desactivadas**: las intersecciones simétricas dan error 0, así que el robot sigue recto.

---

## 14. Wi-Fi: redes conocidas y hotspot de configuración

La red la gestiona NetworkManager (incluido en Raspberry Pi OS Bookworm). `wifi.py` (clase `GestorWifi`) la controla con `nmcli` desde un hilo propio de `cerebro.py`, así que no hay otro servicio que instalar. El ESP32 no se entera de nada de esto: el enlace UART no depende de la red.

### 14.1 Comportamiento

| Modo | Qué pasa | Pasa a |
|---|---|---|
| `ARRANCANDO` | NetworkManager prueba solo las redes guardadas | `CONECTADO` si conecta; `HOTSPOT` si en `wifiEsperaInicial` (45 s) no hay red |
| `CONECTADO` | Si se cae la red, NetworkManager reintenta solo | `HOTSPOT` tras 60 s sin red **y con el carrito detenido** |
| `HOTSPOT` | La Pi crea la red `Seguidor-Config` (WPA2) y el dashboard queda en `http://10.42.0.1/`, completo: se puede calibrar y correr igual. Cada `wifiReintento` (120 s), si el carrito está detenido y **ningún móvil está conectado al hotspot**, vuelve a probar las redes conocidas | `PROBANDO` |
| `PROBANDO` | Baja el hotspot (la radio no puede ser punto de acceso y cliente a la vez) y prueba la red pedida o las conocidas, 30 s como máximo | `CONECTADO`, o de vuelta a `HOTSPOT` con el error |
| `SIN_RED` | No se pudo crear el hotspot (p. ej. falta el país Wi-Fi): se reintenta cada `wifiReintento` | `PROBANDO` |
| `DESACTIVADO` | Sin `nmcli` (PC, pruebas) o con `--sin-wifi`: no hace nada | — |

Reglas:
- **Ningún cambio de red con el carrito en marcha o calibrando**: las órdenes del dashboard devuelven 409 y los cambios automáticos esperan. Al cambiar de red el móvil perdería el dashboard y el botón PARAR.
- **Tampoco se puede ARRANCAR mientras está `PROBANDO`** (`puedeArrancar` en `actualizar()`). El gestor marca `PROBANDO` *antes* de comprobar que el carrito está detenido, así nunca coinciden.
- Una red agregada desde el dashboard que no conecta se **borra** de NetworkManager: una contraseña errónea no queda guardada. Después se prueban las conocidas y, si tampoco, vuelve el hotspot.
- El perfil del hotspot se crea con `autoconnect no`, para que NetworkManager nunca lo prefiera a una red real.
- Con el hotspot arriba la radio no siempre puede escanear: la lista de redes es la del último escaneo (justo antes de levantar el hotspot). **Actualizar lista** intenta un escaneo nuevo y, si falla, deja la anterior.
- Los móviles conectados al hotspot se cuentan con `iw dev wlan0 station dump`; si esa orden falla, se asume que hay alguno.
- Los SSID y contraseñas se pasan a `nmcli` como argumentos sueltos (sin shell). La contraseña viaja en el **cuerpo** del POST, nunca en la URL.

### 14.2 Uso desde el dashboard

Tarjeta **Wi-Fi de la Raspberry Pi**, al final de la página:
1. Estado: red e IP, o el hotspot activo, o la red que se está probando. El último error aparece en rojo.
2. Elige la red de la lista (u **Otra red (oculta)** y escribe su nombre), escribe la contraseña (vacía si es abierta) y pulsa **CONECTAR**.
3. El móvil se desconecta de la Pi mientras prueba. Si conecta, conecta el móvil a esa misma red y abre `http://seguidor.local/`. Si falla, en unos 30 s vuelve `Seguidor-Config`: reconéctate y verás el error.
4. **Reintentar redes conocidas**, **Actualizar lista** y **Olvidar** (en cada red guardada salvo la activa).

Con el carrito en marcha o calibrando, los botones se deshabilitan y aparece "Detén el carrito para cambiar de red".

### 14.3 Instalación (una vez)

1. **Permiso para NetworkManager.** El servicio corre como tu usuario, fuera de una sesión de escritorio, y polkit le niega `nmcli` por defecto. Ajusta el usuario de `50-seguidor-wifi.rules` (trae `pi`) y cópialo:
   ```
   sed -i "s/subject.user == \"pi\"/subject.user == \"$USER\"/" ~/seguidor/50-seguidor-wifi.rules
   sudo cp ~/seguidor/50-seguidor-wifi.rules /etc/polkit-1/rules.d/
   ```
   Comprobación: `nmcli connection show` y `nmcli device wifi list` funcionan sin `sudo` (polkit aplica la regla al momento).
2. **País Wi-Fi** configurado (`sudo raspi-config` → *Localisation Options* → *WLAN Country*). Sin él la radio no emite y el gestor queda en `SIN_RED`.
3. **`seguidor.service`** depende de `NetworkManager.service` y ya no de `network-online.target`: sin red, esperar a `network-online` retrasaría el arranque del cerebro (y del hotspot). Si actualizas desde una versión anterior, vuelve a copiarlo (ajustando usuario y ruta) y haz `sudo systemctl daemon-reload`.

### 14.4 Parámetros (solo en `config.json`)

No están en el formulario del dashboard; se editan en `~/seguidor/config.json` con el servicio detenido.

| Clave | Por defecto | Descripción |
|---|---|---|
| `wifiHotspotSsid` | `Seguidor-Config` | Nombre de la red que crea la Pi |
| `wifiHotspotClave` | `seguidor2026` | Contraseña WPA2 del hotspot (8–63 caracteres). **Cámbiala** |
| `wifiEsperaInicial` | 45 s (10–600) | Espera a una red conocida al arrancar antes de levantar el hotspot |
| `wifiReintento` | 120 s (30–3600) | Cada cuánto se reintentan las redes conocidas con el hotspot arriba |

Las redes guardadas y sus contraseñas no están en `config.json`: las guarda NetworkManager en `/etc/NetworkManager/system-connections/`. El dashboard nunca muestra contraseñas.

### 14.5 Endpoints

| Ruta | Cuerpo (`application/x-www-form-urlencoded`) | Efecto |
|---|---|---|
| `POST /wifi/conectar` | `ssid`, `clave` (vacía = red abierta) | Prueba esa red y la guarda si conecta |
| `POST /wifi/reintentar` | — | Prueba las redes conocidas |
| `POST /wifi/olvidar` | `ssid` (nombre de la red guardada) | Borra esa red (no la activa) |
| `POST /wifi/escanear` | — | Actualiza la lista de redes visibles |

Respuestas: 200 si se encoló; 409 con el carrito en marcha o calibrando; 400 si faltan datos o la clave no tiene 8–63 caracteres; 503 con el Wi-Fi desactivado. `/estado` incluye `wifi`: `modo`, `ssid` (conexión activa o hotspot), `ip`, `redes` (`ssid`, `senal`, `segura`), `guardadas`, `probando`, `ultimoError` y `bloqueado`.
