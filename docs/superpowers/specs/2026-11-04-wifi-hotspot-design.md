# Wi-Fi con redes conocidas y hotspot de configuración (Raspberry Pi 5)

Fecha: 04/11/2026 · Estado: aprobado e implementado (pendiente de prueba en la Pi; ver `PENDIENTES.md`).

## 1. Objetivo

Hoy la Pi solo conoce la red Wi-Fi que se grabó con Raspberry Pi Imager. Si esa red no está, la Pi queda sin red y el dashboard es inalcanzable.

Queremos que, al arrancar, la Pi:

1. intente conectarse a las redes que ya conoce;
2. si no lo logra, levante su propio hotspot (`Seguidor-Config`), desde el cual el móvil abre el dashboard **completo** (el carrito se puede usar igual) y, en una sección nueva **Wi-Fi**, elige una red, escribe la contraseña y conecta;
3. siga intentando las redes conocidas mientras está en hotspot, sin echar a un móvil que esté usando el dashboard.

### Criterios de éxito

- Sin red conocida a la vista, a los ~45 s del arranque aparece la red `Seguidor-Config` y `http://10.42.0.1/` muestra el dashboard.
- Desde esa página se conecta la Pi a una red nueva; la red queda guardada y en el siguiente arranque se usa sola.
- Con contraseña errónea, la Pi vuelve al hotspot y el dashboard muestra el error.
- Mientras el carrito corre, calibra o gira, ninguna acción de Wi-Fi se ejecuta (ni manual ni automática).
- `ejecutar_pruebas.py` pasa en el PC, incluida la prueba nueva, sin hardware ni `nmcli`.

### Fuera de alcance

- Portal cautivo (que el móvil abra la página solo al conectarse). Se abre `http://10.42.0.1/` a mano.
- Redes empresariales (WPA2-Enterprise / 802.1X) y configuración de IP fija.
- Cambiar la contraseña del hotspot desde el dashboard (se cambia en `config.json`).
- Cambios en el ESP32: el enlace UART no depende de la red.

## 2. Decisiones

| Decisión | Elección | Motivo |
|---|---|---|
| Cómo se ingresan los datos | Hotspot + página web | La Pi no tiene pantalla ni teclado |
| Qué se puede hacer en hotspot | Dashboard completo + Wi-Fi | Correr en pista aunque no haya router |
| Implementación | Módulo propio `RaspberryPi5/wifi.py` con `nmcli`, servido por el mismo servidor de `cerebro.py` | NetworkManager ya viene en Bookworm; un solo servicio y un solo puerto 80. Comitup se descartó porque ocupa el puerto 80 en modo hotspot |
| Cambios de red con el carrito en marcha | Prohibidos | Al cambiar de red el móvil pierde el dashboard y el botón PARAR |

## 3. Arquitectura

```
cerebro.py
├── Cerebro                 (sin cambios de lógica de control)
├── ManejadorHTTP           + rutas /wifi/*
└── main()                  + crea GestorWifi y su hilo
wifi.py  (nuevo)
└── GestorWifi              máquina de estados + cola de órdenes + llamadas a nmcli
```

`GestorWifi` no importa nada de `cerebro.py`. Recibe por constructor:

- `ejecutar(args, timeout) -> (codigo, salida)`: envoltorio de `subprocess.run`. Las pruebas lo sustituyen por un `nmcli` falso.
- `puedeCambiar() -> bool`: lo da `main()`; toma `Cerebro.lock` y devuelve `not robotActivo and not calibrando` (el giro y las acciones de color solo existen con `robotActivo`, y `detenerRobot()` los cancela).
- `config`: dict con `wifiHotspotSsid`, `wifiHotspotClave`, `wifiEsperaInicial`, `wifiReintento`.
- `reloj`: `time.monotonic` (falso en pruebas).

Todo el trabajo lento (`nmcli` puede tardar hasta 30 s) ocurre en **el hilo propio de `GestorWifi`**, nunca en un manejador HTTP ni bajo `Cerebro.lock`. Los manejadores HTTP solo encolan órdenes y leen un estado en caché protegido por el lock propio de `GestorWifi`.

Para poder probarlo sin hilos, la lógica vive en `paso(ahora)`, que el hilo llama cada 1 s (mismo patrón que `pasoControl()` / `avanzarCalibracion()`).

## 4. Máquina de estados

| Estado | Qué pasa | Sale a |
|---|---|---|
| `ARRANCANDO` | NetworkManager prueba solo las redes guardadas (autoconnect). Se consulta cada 1 s si `wlan0` está conectada. | `CONECTADO` si conecta; `HOTSPOT` si pasan `wifiEsperaInicial` (45 s) sin conexión |
| `CONECTADO` | Se guarda SSID e IP. Si se pierde la conexión, NetworkManager reintenta solo. | `HOTSPOT` si lleva 60 s sin conexión **y** `puedeCambiar()` |
| `HOTSPOT` | Antes de levantarlo se hace un escaneo y se guarda la lista de redes. Hotspot WPA2 con `nmcli device wifi hotspot`, IP `10.42.0.1`. Cada `wifiReintento` (120 s), si `puedeCambiar()` y **no hay clientes conectados al hotspot**, se intentan las redes conocidas. | `PROBANDO` |
| `PROBANDO` | Se baja el hotspot (la radio no puede ser punto de acceso y cliente a la vez) y se intenta conectar: a una red pedida desde el dashboard (`nmcli device wifi connect <ssid> password <clave>`) o a las conocidas (`nmcli device connect wlan0`). Límite de 30 s. | `CONECTADO` si conecta; `HOTSPOT` si falla, con `ultimoError` |

Reglas:

- El perfil del hotspot se crea con `autoconnect no`, para que NetworkManager nunca lo prefiera a una red real.
- Una red pedida desde el dashboard que falla se **borra** del NetworkManager, para que una contraseña errónea no quede guardada.
- Si `nmcli` no existe (PC, pruebas sin stub) o se pasa `--sin-wifi`, el gestor queda en `DESACTIVADO` y no hace nada; `cerebro.py` funciona como hoy.

### Clientes del hotspot

Se consultan con `iw dev wlan0 station dump` (viene con Raspberry Pi OS). Si la orden falla, se asume que **hay** clientes (no echar a nadie por un error).

### Escaneo en modo hotspot

La radio de la Pi 5 puede no escanear con el hotspot activo. La lista que muestra el dashboard es la del último escaneo (hecho justo antes de levantar el hotspot). El botón **Actualizar lista** intenta `nmcli device wifi rescan`; si falla, se mantiene la lista en caché. Siempre se puede escribir el SSID a mano (redes ocultas).

## 5. Interfaz HTTP

`/estado` (ya consultado cada 500 ms) incluye un campo nuevo `wifi`, leído de la caché (barato):

```json
"wifi": {
  "modo": "CONECTADO | HOTSPOT | PROBANDO | ARRANCANDO | DESACTIVADO",
  "ssid": "MiRed",            // red actual o SSID del hotspot
  "ip": "192.168.1.50",
  "redes": [{"ssid": "MiRed", "senal": 72, "segura": true}],
  "guardadas": ["MiRed", "Casa"],
  "probando": "Casa",          // red que se está probando, o null
  "ultimoError": "Contraseña incorrecta o red fuera de alcance",
  "bloqueado": false           // true si el carrito corre/calibra/gira
}
```

Órdenes nuevas (POST). **La contraseña va en el cuerpo** (`application/x-www-form-urlencoded`), no en la query string como `/actualizar`, para que no quede en URLs ni logs:

| Ruta | Cuerpo | Efecto |
|---|---|---|
| `POST /wifi/conectar` | `ssid`, `clave` (vacía = red abierta) | Encola la conexión a esa red |
| `POST /wifi/reintentar` | — | Encola un intento con las redes conocidas |
| `POST /wifi/olvidar` | `ssid` | Borra esa red guardada (no se permite borrar la red a la que se está conectado) |
| `POST /wifi/escanear` | — | Encola un rescan |

Respuestas: `200 OK` si se encoló; `409` con mensaje si `puedeCambiar()` es falso; `400` si falta el SSID o la clave tiene menos de 8 caracteres (WPA2). Los SSID y claves se pasan a `nmcli` como argumentos de lista (sin shell), así que no hay inyección de órdenes.

## 6. Dashboard

Sección nueva **Wi-Fi**, plegable, al final de la página:

- Línea de estado: `Conectado a MiRed (192.168.1.50)` · `Hotspot Seguidor-Config (10.42.0.1)` · `Probando Casa…` · último error en rojo.
- Lista de redes visibles (SSID, barras de señal, candado), un campo de contraseña y **Conectar**. Campo extra para SSID oculto.
- **Reintentar redes conocidas**, **Actualizar lista** y la lista de guardadas con **Olvidar**.
- Con `bloqueado` todos los botones se deshabilitan y se muestra "Detén el carrito para cambiar de red".
- Antes de **Conectar** se avisa: "El móvil se desconectará del hotspot. Si la conexión funciona, conecta el móvil a <red> y abre http://seguidor.local/. Si falla, vuelve a Seguidor-Config."

## 7. Configuración y persistencia

- Las redes las guarda **NetworkManager** (`/etc/NetworkManager/system-connections/`), no `config.json`. El dashboard nunca muestra contraseñas guardadas.
- `config.json` y `PARAMETROS_POR_DEFECTO` ganan cuatro claves (solo se editan en el archivo; no van al formulario de ajustes):
  - `wifiHotspotSsid`: `"Seguidor-Config"`
  - `wifiHotspotClave`: `"seguidor2026"` (mínimo 8; cambiarla en cada Pi)
  - `wifiEsperaInicial`: `45` (s)
  - `wifiReintento`: `120` (s)

## 8. Instalación en la Pi (una vez)

1. **Permiso para usar NetworkManager sin root.** El servicio corre como `pi`, fuera de una sesión gráfica, así que polkit niega por defecto. Nuevo archivo del repo `RaspberryPi5/50-seguidor-wifi.rules`, que se copia a `/etc/polkit-1/rules.d/`:
   ```js
   polkit.addRule(function(action, subject) {
       if (action.id.indexOf("org.freedesktop.NetworkManager.") == 0 && subject.user == "pi") {
           return polkit.Result.YES;
       }
   });
   ```
   (cambiar `pi` por el usuario, igual que en `seguidor.service`).
2. **`seguidor.service`**: `After=network-online.target` / `Wants=network-online.target` pasan a `After=NetworkManager.service` / `Wants=NetworkManager.service`. Si no hay red, `network-online.target` retrasaría el arranque del cerebro hasta que se agote su espera, y el carrito no tendría dashboard ni hotspot durante ese tiempo.
3. Comprobar que el país Wi-Fi está configurado (`raspi-config` → *Localisation* → *WLAN Country*); sin él la radio no emite.

## 9. Errores y casos límite

| Caso | Comportamiento |
|---|---|
| Contraseña errónea | `PROBANDO` → `HOTSPOT` en ≤ 30 s, perfil borrado, `ultimoError` visible |
| El carrito arranca mientras se está `PROBANDO` | No puede pasar: `/actualizar` con `activo=1` se rechaza si el gestor está en `PROBANDO` (nueva condición en `puedeArrancar`) |
| `nmcli` cuelga | `timeout` en cada llamada (30 s conectar, 10 s el resto); se trata como fallo |
| El hotspot no se puede crear | Se reintenta en cada `wifiReintento`; se escribe en el log (`journalctl -u seguidor`) |
| Se cae el router en mitad de una carrera | No se toca nada hasta que el carrito se detenga; el control UART sigue igual |
| Excepción en el hilo Wi-Fi | Se registra en el log y el hilo sigue (`try/except` por paso); nunca tumba `cerebro.py` |

## 10. Pruebas

Nueva `RaspberryPi5/pruebas/prueba_wifi.py`, con `nmcli` e `iw` falsos y reloj falso, llamando a `GestorWifi.paso()` directamente:

1. Sin red conocida: a los 45 s levanta el hotspot con el SSID y la clave de la config, `autoconnect no`.
2. Red conocida disponible: queda en `CONECTADO` sin levantar el hotspot.
3. Conectar desde hotspot con éxito → `CONECTADO`; con clave errónea → `HOTSPOT`, perfil borrado y `ultimoError`.
4. `puedeCambiar()` falso: `GestorWifi.ordenar()` devuelve `(409, mensaje)` y no se llama a `nmcli`; los reintentos automáticos no ocurren.
5. Reintento automático: no ocurre con clientes en el hotspot; sí ocurre sin clientes.
6. Validación: SSID vacío o clave de menos de 8 → `(400, mensaje)`.
7. `nmcli` ausente → `DESACTIVADO` y `cerebro.py` arranca igual.
8. El SSID con espacios y comillas llega a `nmcli` como un único argumento.

Además, en `prueba_interruptor.py` o una prueba nueva: `/actualizar` con `activo=1` se rechaza en `PROBANDO`.

La prueba en hardware (hotspot real, móvil, contraseña errónea, reinicio) la hace Adrián en la Pi; se añade como pendiente en `PENDIENTES.md`.

## 11. Archivos

| Archivo | Cambio |
|---|---|
| `RaspberryPi5/wifi.py` | Nuevo: `GestorWifi` |
| `RaspberryPi5/cerebro.py` | Rutas `/wifi/*`, campo `wifi` en `estado()`, condición en `puedeArrancar`, 4 claves nuevas, opción `--sin-wifi`, arranque del hilo en `main()` |
| `RaspberryPi5/dashboard.html` | Sección Wi-Fi |
| `RaspberryPi5/seguidor.service` | Dependencia de `NetworkManager.service` |
| `RaspberryPi5/50-seguidor-wifi.rules` | Nuevo: regla polkit |
| `RaspberryPi5/pruebas/prueba_wifi.py` | Nueva prueba |
| `RaspberryPi5/FUNCIONAMIENTO.md`, `README.md`, `CLAUDE.md`, `PENDIENTES.md` | Documentar instalación, uso y la prueba pendiente en hardware |
