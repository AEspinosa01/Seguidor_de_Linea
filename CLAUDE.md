# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Firmware for a PID line-following robot with an MX1508/MX1616 motor driver. Code, comments, identifiers and docs are all in Spanish; keep it that way. There are two versions:

- **Standalone (original):** everything runs on an ESP32-S3 DevKit. Single sketch `ESP32_S3/ESP32_S3.ino`, documented in `ESP32_S3/FUNCIONAMIENTO.md`. Most of this file describes it. Keep it intact as the fallback.
- **Raspberry Pi 5 brain + ESP32-S3 slave (current):** `RaspberryPi5/cerebro.py` (+ `dashboard.html`, `seguidor.service`) makes every decision. `ESP32_S3_Esclavo/ESP32_S3_Esclavo.ino` only reads sensors and drives actuators. Documented in `RaspberryPi5/FUNCIONAMIENTO.md`. See "Pi 5 + ESP32 version" below.

When behavior changes, update the matching `FUNCIONAMIENTO.md`.

## Build / flash

There is no build system, test suite or linter. The sketch is compiled and uploaded from the Arduino IDE. `arduino-cli` is not on PATH, but if it gets installed the equivalent is:

```
arduino-cli compile --fqbn esp32:esp32:esp32s3 ESP32_S3
arduino-cli upload  --fqbn esp32:esp32:esp32s3 -p <COMx> ESP32_S3
arduino-cli monitor -p <COMx> -c baudrate=115200
```

Dependencies:
- **Arduino-ESP32 core 3.x** (3.3.12 is installed). The code uses the 3.x pin-based LEDC API (`analogWriteFrequency(pin, freq)`, `analogWriteResolution(pin, bits)`) and `neopixelWrite`, so it does not compile on core 2.x.
- **Adafruit TCS34725** library.

Verification is done on hardware: the serial monitor prints the reset cause and the IP, and the web dashboard at `http://<IP>/` shows live sensor data.

## Architecture

The whole program lives in one file and has three parts:

1. **Non-blocking `loop()` scheduler.** The loop does no `delay()`. On every pass it calls `server.handleClient()`, then runs two tasks timed with `millis()`: the TCS34725 color read every 100 ms (`INTERVALO_RGB`) and the control step every 10 ms (`INTERVALO_PID`). Anything added to the loop must stay non-blocking or it will slow down the PID. The one exception is `ejecutarGiro()` (the intersection turn), which blocks for up to about 2.5 s with `delay()` and a `while`. While it runs, the web server does not respond, so the dashboard's PARAR button does nothing.
   - The TCS registers are read with `tcs.read16()` instead of `getRawData()` on purpose: `getRawData()` waits about 25 ms for the integration time.

2. **Control path.** Each control step does the following:
   - Reads 7 IR sensors into `lecturasIR[]`. Index 0 and 6 are analog (outer "memory" sensors). Index 1–5 are digital and read inverted (`!digitalRead`), so `1` means line.
   - Updates `direccionProximoGiro` when an analog sensor reads below `umbralGiro`.
   - If both lateral digital sensors see line and `girosHabilitados` is on, it calls `ejecutarGiro()`. Otherwise it runs the PID: `calcularError()` takes a weighted average of the 5 digital sensors, then the correction plus `balanceMotores` (trim) goes to `moverMotores()`, which clamps each motor to `±velocidadMax`.

3. **Web dashboard and persistence.**
   - The HTML/JS lives in the PROGMEM string `HTML_DASHBOARD`. The page polls `GET /estado` every 500 ms. `manejarEstado()` builds that JSON with `snprintf` into a fixed `static char json[768]` buffer, which avoids fragmenting the heap. If you add fields, keep the buffer large enough.
   - `POST /actualizar` takes its parameters in the query string. Every parameter except `activo` is clamped and then written to NVS (`Preferences` namespace `pid_config`).
   - **The global initializers at the top of the file are not the real defaults.** `cargarParametrosNVS()` overwrites them before any hardware is configured, so the real defaults are the fallback values passed to `preferences.get*()`.
   - Adding a tunable parameter means touching six places: the global variable, `cargarParametrosNVS`, `guardarParametrosNVS`, the `manejarEstado` JSON, `manejarActualizar`, and the HTML input plus `guardarParametros()` in the JS.

## Pi 5 + ESP32 version

- **Pin assignments and the original global declarations are kept on purpose** (user requirement). The control variables (`Kp`, `velocidadBase`, `direccionProximoGiro`, …) live as attributes of `Cerebro` in `cerebro.py` with the same names and initial values. As before, those initial values are not the real defaults: `cargarParametros()` overwrites them from `config.json`, and `PARAMETROS_POR_DEFECTO` holds the fallbacks.
- **Link:** UART, 460800 8N1. ESP32 UART0 (`Serial0`) on GPIO 44 (RX) / 43 (TX) ↔ Pi GPIO 14/15 (`/dev/ttyAMA0`). These link pins are fixed by the built hardware, as are all the original pins: don't change them. UART0 is shared with the DevKit's USB-UART bridge, so flashing goes through the native "USB" port, and the ROM boot log arrives at the Pi as a few rejected frames. One text frame per line, `<cuerpo>*<XX>\n` with an XOR checksum. ESP→Pi: `S` (7 IR, every 10 ms), `C` (raw RGBC, every 100 ms), `H` (boot) / `I` (every 1 s: uptime, tcs, errors, reset cause). Pi→ESP: `M,izq,der` (one per `S`), `F` (PWM freq), `L` (TCS LED), `I,<ms>` (color read interval, 20–500; the slave's `INTERVALO_RGB` is a variable, not a constant; unrelated to the ESP→Pi `I` status frame, which goes the other way), `N,r,g,b` (NeoPixel). Lines starting with `#` are debug text.
- **The ESP32 paces the control loop:** each `S` frame triggers `Cerebro.pasoControl()` on the Pi, which replies with `M`. The ESP32 keeps only safety behavior: it clamps PWM to ±255 and stops the motors (orange NeoPixel) if no `M` arrives for 200 ms. The Pi stops the robot when it sees no `S` for 0.5 s or detects an ESP32 reset, and resends `F`/`L`/`N` when it (re)detects the ESP32.
- **The intersection turn is a non-blocking state machine** (`iniciarGiro` / `avanzarGiro`) with the original timings, so PARAR works during the turn.
- **Two speed profiles:** normal (`velocidadBase` / `velocidadMax`, keys `vBase` / `vMax`) and fast (`velocidadBaseRapida` / `velocidadMaxRapida`, keys `vBaseRapida` / `vMaxRapida`). `perfilRapido` (key `rapido`) picks the active one. Always read speeds through `velocidadesPerfil()`, never the attributes directly. The PID, `moverMotores()` and the intersection turn use it. Kp/Ki/Kd and the trim are shared. `frenoCurva` (default 0 = off) slows the **fast** profile by `frenoCurva × |error|` PWM, floored at the normal profile's `velocidadBase`; the PID math itself lives in `calcularCorreccionPID()`. The robot needs about PWM 180 to overcome its inertia.
- **Color actions:** while running, a `ROJO` / `VERDE` / `AZUL` reading from `identificarColor()` triggers the action assigned to that color: `PERFIL` toggles the speed profile for this run only (`perfilCambiadoPorColor`; config untouched), `DETENER` stops 10 s (`ACCION_PAUSA`, the assignment asks for 10 s), `RETROCEDER` reverses straight 3 s with no PID, always at the **normal** profile's `velocidadBase` even from the fast profile (reversing with the IR array ~15 cm ahead of the axle loses the line at speed; closed-loop reverse was tried and made it worse). The profile does not change, so the robot resumes at the speed it had. Triggering happens in `procesarColorAccion()` on each `C` frame, and the timed actions advance in `avanzarAccionColor()`, another non-blocking state machine. Start flow is CALIBRAR → INICIAR (opens the per-color dropdowns) → ARRANCAR. `activo=1` only starts with valid `accionRojo` / `accionVerde` / `accionAzul`, and those are not persisted. Each mark fires once (`colorBloqueado` + `COLOR_REARME`): the block is not released while an action or turn is running, and the `COLOR_REARME` timer restarts when the action ends. Otherwise the reading flickers at the mark's edge while stopped and the robot stops again. The mark that caused a reverse is skipped on the way back (`colorIgnorarUnaVez`, also consumed when `colorBloqueado` covers that pass). Color classification goes through `Cerebro.clasificarColor()`. With all five references in `coloresRef` (`FONDO`, `LINEA`, `ROJO`, `VERDE`, `AZUL`, saved from the dashboard and persisted in `config.json`), it picks the nearest reference by chroma and brightness relative to `FONDO`. If the nearest is an action color, every channel (R, G, B, C) must also be within ±`margenColor` % of that reference (`desvioReferencia()`, floor `CUENTAS_MIN_DESVIO`), or the result is `FUERA_DE_MARGEN`. An action also needs `confirmColor` consecutive readings of the same color. Both are dashboard params, as is `intervaloColor` (ms between color reads, sent to the slave as `I,<ms>`); detection delay is about `intervaloColor × confirmColor`. The **LECTURA DE COLORES** toggle (`coloresHabilitados`, key `colores`, persisted) turns color actions off. When it is off, `activo=1` does not require the three action params. The chroma weight `PESO_TONO` is scaled down for readings darker than the darkest color reference, because the black line's few counts make its chroma noise. Otherwise it falls back to the fixed-threshold `identificarColor()`, which misclassifies white (reddish at LED 255 → `ROJO`; neutral → `AZUL`), and color actions are disabled. The slave runs the TCS34725 at 24 ms integration and **16x gain**, because at 4x the counts were too low and noise produced false colors. References depend on that setting: `VERSION_REFERENCIAS` is persisted as `versionReferencias`, and references from another version are discarded on load. Bump it whenever the sensor gain or integration time changes. There are no default references (default `bTCS` is 255). Changing `bTCS` clears the references.
- **Outer-sensor calibration** is another non-blocking state machine (`iniciarCalibracion` / `avanzarCalibracion`, constants `CALIB_*`). The robot spins in place at `CALIB_VELOCIDAD` (180, not clamped by the profile's max speed), records min/max of sensors 0 and 6, and sets per-sensor thresholds `umbralIzq` / `umbralDer` at the midpoint. INICIAR requires a successful calibration, and starting consumes it (`calibracionValida`), so every run needs a new one. `umbralGiro` is only the fallback before the first calibration. On the Pi version a mark reads **above** the threshold (`ext > umbral`), the opposite of the standalone sketch. Calibrated thresholds are not persisted.
- **Threading in `cerebro.py`:** one serial thread (`bucleEnlace`) plus `ThreadingHTTPServer`. Every state access happens under `Cerebro.lock`. Only the serial thread writes to the port. HTTP handlers queue frames with `encolar()`.
- **Adding a tunable parameter** means touching the `Cerebro` attribute, `PARAMETROS_POR_DEFECTO`, `cargarParametros`, `guardarParametros`, `estado()`, `actualizar()`, the HTML input plus `guardarParametros()` in the JS, and, if the ESP32 has to apply it, a new frame type on both sides.
- **Build/verify:** the slave compiles with the same `arduino-cli` command (FQBN `esp32:esp32:esp32s3`, sketch `ESP32_S3_Esclavo`). A copy of `arduino-cli` ships with the Arduino IDE at `C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe`. The Pi side needs Python 3 and `pyserial` (`sudo apt install python3-serial`).
- **Simulation tests:** `python RaspberryPi5/pruebas/ejecutar_pruebas.py` runs the `prueba_*.py` files, which feed fake ESP32 frames to `Cerebro`. They stub `serial`, use temp config files and need no hardware. Run them after changing `cerebro.py`, and update the matching test when a behavior change is intended. `pruebas/analisis/` holds manual noise analyses of the color classifier.
- **Open work is tracked in `PENDIENTES.md`** (as of 2026-11-04 color detection was reported working on the track after the `intervaloColor` change, so that file's color item may be stale; fast-profile control and reverse behavior are being tuned on the track). Last recorded: false color readings, mostly VERDE and AZUL; the calibration spin slipping at PWM 180 and falling short. The outer-sensor polarity is confirmed correct (`ext > umbral`) and must not be changed. Check that file before starting new work, and update it when an item is resolved.

## Notes

- Wi-Fi credentials are hardcoded in the original `.ino`. `setup()` blocks until Wi-Fi connects. The slave sketch has no Wi-Fi.
- The NeoPixel shows state: orange while booting or connecting, red when stopped, green when running (`actualizarLEDEstado()`).
- The robot always boots stopped: `robotActivo` is never saved to NVS.
