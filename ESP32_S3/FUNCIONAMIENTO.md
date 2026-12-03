# Seguidor de Línea PID — ESP32-S3

Documentación del firmware [ESP32_S3.ino](ESP32_S3.ino).

El programa controla un robot seguidor de línea con:

- **Control PID** sobre un array de 5 sensores IR digitales.
- **Bifurcaciones con memoria**: 2 sensores IR analógicos exteriores detectan marcas laterales que deciden hacia dónde girar en la próxima intersección.
- **Sensor de color TCS34725** (I²C) con clasificación básica de color.
- **Dashboard web** servido por el propio ESP32 para ver los sensores en vivo y ajustar parámetros sin reprogramar.
- **Persistencia en flash (NVS)** de todos los parámetros de ajuste.
- **Diagnóstico de reinicios**: muestra la causa del último reinicio (brownout, watchdog, crash, etc.).

**Hardware:** ESP32-S3 DevKit + driver de motores MX1508 / MX1616.

---

## 1. Mapa de pines

### Sensores IR

| Posición | Pin | Tipo | Índice en el dashboard |
|---|---|---|---|
| Exterior izquierdo (memoria) | GPIO 1 | Analógico | 0 |
| Lateral izquierdo | GPIO 8 | Digital | 1 |
| Centro-izquierdo | GPIO 18 | Digital | 2 |
| Centro | GPIO 17 | Digital | 3 |
| Centro-derecho | GPIO 16 | Digital | 4 |
| Lateral derecho | GPIO 15 | Digital | 5 |
| Exterior derecho (memoria) | GPIO 2 | Analógico | 6 |

Los sensores digitales se leen **invertidos** (`!digitalRead(...)`): el módulo entrega `LOW` cuando ve la línea y el código lo convierte en `1` = línea detectada.

### Motores (MX1508)

| Señal | Pin | Función |
|---|---|---|
| IN1 | GPIO 4 | Motor izquierdo, adelante |
| IN2 | GPIO 5 | Motor izquierdo, atrás |
| IN3 | GPIO 6 | Motor derecho, adelante |
| IN4 | GPIO 7 | Motor derecho, atrás |

PWM de 8 bits (0–255). La frecuencia es configurable desde el dashboard.

### Sensor de color TCS34725 y otros

| Señal | Pin |
|---|---|
| SDA | GPIO 11 |
| SCL | GPIO 12 |
| LED del TCS (brillo por PWM) | GPIO 13 |
| INT del TCS (pull-up, no usado) | GPIO 14 |
| NeoPixel integrado | GPIO 38 (o `PIN_RGB_BUILTIN`) |

El TCS se configura con integración de 24 ms y ganancia 4×.

---

## 2. Arranque (`setup()`)

1. Inicia el puerto serie a **115200 baudios**.
2. Lee y guarda la **causa del último reinicio** (`esp_reset_reason()`).
3. Carga los parámetros guardados en **NVS** (`cargarParametrosNVS()`).
4. Enciende el NeoPixel en **naranja** (indica "arrancando").
5. Configura el LED del TCS con su brillo guardado.
6. Inicia el bus I²C y busca el TCS34725. Si no lo encuentra, avisa por serie y sigue funcionando sin él.
7. Configura los pines de sensores y motores, y deja los motores parados.
8. Se conecta al **Wi-Fi** y **espera hasta conectarse** (bloqueante: sin Wi-Fi el robot no termina de arrancar). Después desactiva el ahorro de energía del Wi-Fi (`WiFi.setSleep(false)`) para que el dashboard responda con menos retraso.
9. Imprime la IP por el monitor serie.
10. Pone el NeoPixel en **rojo** (robot detenido) y arranca el servidor web en el puerto 80.

> La IP que aparece en el monitor serie es la que hay que abrir en el navegador para usar el dashboard.

---

## 3. Bucle principal (`loop()`)

El `loop()` no usa `delay()`. Reparte el trabajo en tareas con su propio intervalo, medido con `millis()`:

| Tarea | Frecuencia | Qué hace |
|---|---|---|
| Servidor web | En cada vuelta | Atiende las peticiones HTTP |
| Sensor de color | Cada **100 ms** | Lee R, G, B, Clear y clasifica el color |
| Control | Cada **10 ms** (100 Hz) | Lee los sensores IR y mueve los motores |

```mermaid
flowchart TD
    A[Leer 7 sensores IR] --> B{¿Robot activo?}
    B -- No --> Z[Motores parados]
    B -- Sí --> C[Actualizar memoria de giro<br/>con sensores exteriores]
    C --> D{¿Bifurcaciones activas<br/>y ambos laterales en línea?}
    D -- Sí --> E[ejecutarGiro]
    D -- No --> F[Calcular error → PID]
    F --> G[Aplicar balance y corrección]
    G --> H[moverMotores]
```

---

## 4. Control PID

### 4.1 Cálculo del error

`calcularError()` convierte el patrón de los 5 sensores digitales en un error entre **-4** y **+4**. Negativo = la línea está a la izquierda; positivo = a la derecha.

Usa un **promedio ponderado** de los sensores activos, con pesos `-4, -2, 0, +2, +4`:

```
error = (suma de los pesos de los sensores activos) / (número de sensores activos)
```

Con los patrones habituales da estos valores:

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

- **Línea perdida** (todo en 0): devuelve el último error. Así el robot sigue girando hacia el lado por donde se le escapó la línea.
- **Otros patrones** (curvas cerradas, línea ancha, varios sensores a la vez): el promedio da un error proporcional a dónde está la línea. Las intersecciones simétricas dan 0.

Al pulsar **INICIAR**, el error, la integral y la derivada se ponen a 0 para que no arrastren valores de la carrera anterior.

### 4.2 Fórmula

```
integral    = constrain(integral + error, -50, 50)   // anti-windup
derivativa  = error - ultimoError
correccion  = Kp·error + Ki·integral + Kd·derivativa
```

### 4.3 Aplicación a los motores

```
baseIzq = velocidadBase + balance
baseDer = velocidadBase - balance

velIzq  = baseIzq + correccion
velDer  = baseDer - correccion
```

- El **balance (trim)** compensa diferencias entre los motores. Si el robot se desvía a la izquierda yendo recto, se sube el balance (más fuerza al motor izquierdo).
- `moverMotores()` limita cada motor a `±velocidadMax`. Un valor negativo hace girar ese motor hacia atrás.

Ejemplo con los valores por defecto (Kp = 20, Kd = 12, base = 110): con un error de +2 que viene de 0, la corrección es 20·2 + 12·2 = 64. El motor izquierdo va a 174 (limitado a 160) y el derecho a 46.

---

## 5. Bifurcaciones con memoria

Se activa con el botón **BIFURCACIONES** del dashboard.

### 5.1 Memoria de dirección

Los dos sensores analógicos exteriores (GPIO 1 y 2) buscan marcas al costado de la pista. Una lectura **por debajo de `umbralGiro`** (por defecto 2000, en escala 0–4095) cuenta como marca:

- Marca a la **izquierda** → próximo giro = izquierda (`-1`).
- Marca a la **derecha** → próximo giro = derecha (`+1`).
- Sin marcas, el valor por defecto es **izquierda**.

La memoria se actualiza siempre que el robot está activo, aunque las bifurcaciones estén desactivadas. Gana la última marca vista.

### 5.2 Detección de intersección

Hay intersección cuando **los dos sensores laterales** (GPIO 8 y 15) ven línea al mismo tiempo.

### 5.3 Maniobra de giro (`ejecutarGiro()`)

1. Se detiene **100 ms**.
2. Avanza recto **150 ms** para centrar el eje sobre el cruce.
3. Gira sobre sí mismo (un motor adelante y el otro atrás) hacia la dirección guardada durante **250 ms**, a ciegas, para salir de la línea actual.
4. Sigue girando hasta que el **sensor central** vuelve a ver línea, con un **máximo de 2 s**.
5. Se detiene, pone a cero el error y la integral, y la memoria vuelve a "izquierda".

> ⚠️ Esta maniobra es **bloqueante** (usa `delay()` y un `while`). Puede durar hasta unos 2,5 s y mientras tanto el dashboard no responde ni se lee el sensor de color.

---

## 6. Sensor de color TCS34725

Cada 100 ms se leen los valores crudos R, G, B y C (Clear = luz total). Los registros se leen directamente con `tcs.read16()` en lugar de `getRawData()`, porque esa función incluye una espera de unos 25 ms que frenaba el PID. El sensor mide solo de forma continua, así que siempre hay un dato reciente.

`identificarColor()` los clasifica así:

| Condición | Resultado |
|---|---|
| C < 150 | `OSCURO / NEGRO` |
| C > 9800 | `SATURADO (BAJAR LED)` |
| R/(R+G+B) > 0.42 y G/(R+G+B) < 0.35 | `ROJO` |
| G > B por más de 0.05 (normalizado) | `VERDE` |
| B normalizado > 0.32 | `AZUL` |
| Resto | `BLANCO / OTRO` |

El color detectado **solo se muestra** en el dashboard; el control del robot no lo usa todavía. Si aparece "SATURADO", baja el brillo del LED del TCS desde el panel.

---

## 7. Dashboard web

Se abre en `http://<IP-del-ESP32>/`. El navegador consulta el estado cada **500 ms**.

### 7.1 Secciones

- **Banner de reinicio**: si el `uptime` baja entre dos consultas, el ESP32 se reinició. Aparece un aviso rojo parpadeante con la causa.
- **Info de inicio**: causa del último arranque y uptime en segundos.
- **Estado**: CORRIENDO / DETENIDO, próximo giro guardado y botones **INICIAR** / **PARAR**.
- **Sensor de color**: nombre del color, una muestra aproximada del color y los valores R, G, B y Clear.
- **Array de 7 sensores**: se iluminan en verde cuando detectan. Los analógicos (borde azul) muestran el valor crudo y se activan por debajo del umbral.
- **Configuración de memoria**: umbral de los sensores analógicos y botón de bifurcaciones.
- **Ajustes PID y rendimiento**: Kp, Ki, Kd, velocidad base y máxima, trim, frecuencia PWM y brillo del NeoPixel y del LED del TCS.

### 7.2 Endpoints HTTP

| Ruta | Método | Descripción |
|---|---|---|
| `/` | GET | Devuelve la página HTML del dashboard |
| `/estado` | GET | JSON con sensores, color, estado, parámetros, causa de reinicio y uptime |
| `/actualizar` | POST | Cambia parámetros pasados como query string |

Parámetros que acepta `/actualizar`:

| Parámetro | Efecto | ¿Se guarda en flash? |
|---|---|---|
| `activo` (0/1) | Arranca o detiene el robot y cambia el LED | No |
| `giros` (0/1) | Activa o desactiva las bifurcaciones | Sí |
| `umbral` | Umbral de los sensores analógicos | Sí |
| `kp`, `ki`, `kd` | Constantes del PID | Sí |
| `vBase`, `vMax` | Velocidad base y máxima (0–255) | Sí |
| `balance` | Trim izquierda/derecha | Sí |
| `fPwm` | Frecuencia PWM de los motores (se aplica al momento) | Sí |
| `bNeo` | Brillo del NeoPixel (0–255) | Sí |
| `bTCS` | Brillo del LED del TCS (0–255) | Sí |

Los valores fuera de rango se recortan al límite: `umbral` 0–4095, `vBase` y `vMax` 0–255, `balance` -100 a 100, `fPwm` 100–40000 Hz y los brillos 0–255. Kp, Ki y Kd no tienen límite.

Ejemplo:

```
POST http://192.168.1.50/actualizar?kp=25&kd=15&vBase=120
```

---

## 8. Persistencia (NVS)

Los parámetros se guardan en el espacio `pid_config` usando `Preferences`. Se cargan al arrancar y se escriben cada vez que llega un cambio por `/actualizar`, salvo el estado `activo`. El robot **siempre arranca detenido**.

Valores por defecto (primer arranque o flash borrada):

| Clave | Valor por defecto |
|---|---|
| `kp` | 20.0 |
| `ki` | 0.0 |
| `kd` | 12.0 |
| `vBase` | 110 |
| `vMax` | 160 |
| `balance` | 0 |
| `fPwm` | 500 Hz |
| `giros` | false |
| `umbral` | 2000 |
| `bNeo` | 255 |
| `bTCS` | 180 |

> Los valores iniciales de las variables globales en el código (por ejemplo `velocidadBase = 170` o `frecuenciaPWM = 16000`) **no se usan**: `cargarParametrosNVS()` los reemplaza antes de configurar el hardware.

---

## 9. LED de estado (NeoPixel)

| Color | Significado |
|---|---|
| 🟠 Naranja | Arrancando o conectando al Wi-Fi |
| 🔴 Rojo | Conectado, robot detenido |
| 🟢 Verde | Robot corriendo |

---

## 10. Diagnóstico de reinicios

`obtenerCausaReinicio()` traduce `esp_reset_reason()` a texto. Las causas más útiles para depurar:

| Causa | Interpretación habitual |
|---|---|
| `POWER_ON` | Encendido normal |
| `RESET_EXTERNO` | Se pulsó el botón EN/RST |
| `RESET_SOFTWARE` | Reinicio pedido por código |
| `CRASH / PANIC` | Error de ejecución (puntero nulo, desbordamiento, etc.) |
| `WATCHDOG_INT` / `WATCHDOG_TASK` | Algo bloqueó el procesador demasiado tiempo |
| `BROWNOUT` | **Caída de tensión**, normalmente por picos de corriente de los motores. Revisa la batería y añade condensadores |

---

## 11. Guía rápida de ajuste

1. Con el robot **detenido**, pásalo sobre la línea y comprueba en el dashboard que cada sensor se enciende donde corresponde.
2. Ajusta el **umbral** mirando los valores de los sensores analógicos sobre la marca y fuera de ella. Pon el umbral entre ambos valores.
3. Empieza con `Ki = 0` y `Kd = 0`. Sube **Kp** hasta que el robot siga la línea aunque oscile.
4. Sube **Kd** para reducir la oscilación.
5. Usa **Ki** solo si el robot queda siempre desplazado hacia un lado. Normalmente basta con el **balance**.
6. Ve subiendo **vBase** y vuelve a ajustar el PID. Deja **vMax** con margen por encima de vBase para que el PID pueda corregir.

---

## 12. Limitaciones y observaciones

- **Credenciales Wi-Fi fuera del código**: el SSID y la contraseña van en `credenciales.h` (junto al `.ino`), que `.gitignore` excluye de Git. Copia `credenciales.h.ejemplo` como `credenciales.h` y escribe tu red; sin ese archivo el sketch compila pero no se conecta.
- **Arranque bloqueado sin Wi-Fi**: si la red no está disponible, `setup()` se queda esperando y el robot nunca arranca.
- **Giro bloqueante**: durante `ejecutarGiro()` el servidor web no responde, así que el botón PARAR tampoco funciona en ese momento.
- **Intersecciones con bifurcaciones desactivadas**: las intersecciones simétricas dan error 0, así que el robot sigue recto.
- **Frecuencia del LED del TCS**: se configura una sola vez al arrancar. Cambiar `fPwm` desde el dashboard solo afecta a los motores.
- **El pin INT del TCS** está configurado pero no se usa: el sensor se lee por sondeo cada 100 ms.
- **El color no influye en el movimiento**: por ahora el sensor RGB solo sirve para monitorizar.
