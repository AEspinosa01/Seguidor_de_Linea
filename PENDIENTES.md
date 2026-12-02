# Pendientes

Estado del proyecto al 02/12/2026 (versión Raspberry Pi 5 + ESP32-S3; el resto de la tabla es del cierre del 04/11/2026). La documentación de cómo funciona cada parte está en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).

| Tema | Estado |
|---|---|
| Lectura de colores | ✅ Detecta los tres colores en pista tras bajar el intervalo de lectura (`intervaloColor`). Vigilar si reaparecen falsos (sobre todo VERDE y AZUL) |
| Re-disparo al detenerse sobre una marca | 🔧 Corregido (el bloqueo no se libera durante la acción); falta confirmarlo en pista |
| Reversa | 🔧 Recta, sin PID, siempre a la velocidad base del perfil normal; falta confirmar en pista que mantiene la línea |
| Control en perfil rápido | 🔧 Se pierde algo de control; `frenoCurva` (0 = off) listo para ajustar en pista |
| Pausa por color | ✅ Pasó de 5 s a 10 s, como pide el enunciado |
| Giro de calibración | 🔧 Actualización 2: velocidad, tramo y golpe de arranque ajustables desde el dashboard, y el giro se agranda solo si el carrito patina; probada en simulación, falta probarla en pista (sección 0b) |
| Sensores exteriores (polaridad) | ✅ Correctos tal como están: marca = lectura por **encima** del umbral. No tocar |
| Wi-Fi: redes conocidas + hotspot | 🔧 Implementado y probado en simulación (`prueba_wifi.py`); falta probarlo en la Pi (sección 5) |
| Conteo de segmentos rojo/verde/azul | 🔧 Implementado y probado en simulación (`conteoColores`, tarjeta en el dashboard); falta confirmar en pista que cuenta cada marca una sola vez |
| Mensaje de error al cambiar color-acción en marcha | 🔧 Implementado y probado en simulación (HTTP 409 + recuadro rojo); falta probarlo en el dashboard con el carrito real |
| Actualización 1 (02/12/2026): parada por pérdida de línea, motivo de parada, telemetría del enlace, guardado fuera del lock, rechazo de valores vacíos | 🔧 Implementada y probada en simulación (`prueba_seguridad.py`); falta probarla en pista (sección 0) |
| Mejoras de la revisión del 02/12/2026 | 📋 Pendientes, se hacen por actualizaciones pequeñas probadas en pista (sección 6) |

---

## 0. Actualización 1: probar en pista

Solo cambia la Pi (`cerebro.py`, `dashboard.html`): **no hay que reprogramar el ESP32**. En la Pi (rama `actualizacion-1-seguridad`): `cd ~/Seguidor_de_Linea && git pull` y `sudo systemctl restart seguidor`. Para volver atrás: `git checkout main` y reiniciar el servicio.

Qué cambió en el comportamiento del carrito: **solo la parada por pérdida de línea** (por defecto 1000 ms; el resto es diagnóstico y robustez).

Comprobar, en este orden:
1. **Nada cambia con el carrito siguiendo la línea.** Calibrar y arrancar como siempre: misma conducción, colores, conteo y reversa. Si algo se ve distinto, avisar antes de seguir.
2. **Pérdida de línea.** Levantar el carrito de la pista en marcha, o ponerlo sobre fondo blanco: debe pararse a ~1 s y el dashboard debe decir *Motivo de la última parada: PÉRDIDA DE LÍNEA*. Con el campo en 0 no debe pararse.
3. **No dispara en falso.** Dar vueltas completas, con bifurcaciones y marcas de color (la pausa de 10 s y la reversa no cuentan). Si se detiene en un hueco legítimo de la pista, subir `perdidaLinea` en el dashboard o ponerla en 0 y anotar cuánto dura ese hueco.
4. **Motivo de parada.** PARAR debe dejar *PARAR MANUAL*; arrancar de nuevo lo limpia a *NINGUNO*.
5. **Telemetría.** Tras una vuelta, mirar el banner superior: lo esperado son 0 o muy pocas `tardías` y 0 `muy tardías`. **Anotar los números**: sirven para el informe y para decidir si el failsafe de 200 ms del ESP32 puede bajar.
6. **Guardar ajustes.** Borrar un campo del dashboard y pulsar *Guardar*: debe salir `Rechazado: Valor no numérico en: ...` y los valores no deben cambiar.

---

## 0b. Actualización 2: probar el giro de calibración en pista

Rama `actualizacion-2-calibracion` (incluye la actualización 1; **probar primero la sección 0**). Solo cambia la Pi, sin reprogramar el ESP32. En la Pi: `cd ~/Seguidor_de_Linea && git fetch origin && git checkout actualizacion-2-calibracion && git pull` y `sudo systemctl restart seguidor`. Para volver atrás: `git checkout actualizacion-1-seguridad` y reiniciar.

Con los valores por defecto (180 PWM, 300 ms, golpe 0) el giro es **idéntico al de antes** mientras el carrito consiga contraste; solo se agranda cuando falta.

1. **Calibrar como siempre** y mirar *Último giro de calibración* en el recuadro de calibración. Anota: ciclos, tramo final y contraste izq/der.
   - Si termina en **2 ciclos y 300 ms**: el giro ya bastaba y no pasó nada nuevo.
   - Si sale **más ciclos o un tramo mayor que 300 ms**: el carrito patinaba y se agrandó solo. Mejor aún: anota ese tramo final.
2. **Sube `calibTramo`** al tramo final que anotaste, para que la próxima calibración termine en 2 ciclos sin agrandar. Guarda ajustes (no hace falta reiniciar).
3. **Prueba el golpe de arranque**: `calibKick` 80–100 y `calibVelocidad` 150 (o 160). Calibra varias veces y compara si patina menos (menos ciclos, calibración más corta, el carrito acaba centrado donde empezó).
4. **Observa dónde acaba el carrito** después de la calibración: debe quedar centrado sobre la línea. Si queda girado, el giro de la izquierda y el de la derecha no son simétricos (patinaje distinto) y hay que ajustar velocidad o golpe.
5. **Repite 5 calibraciones seguidas** con tus mejores valores: todas deben salir OK. Anota los valores finales para el informe.

---

## 1. Lectura de colores: vigilar las lecturas falsas

**Estado (04/11/2026).** El carrito ya detecta los tres colores en pista. Lo que más ayudó fue poder bajar el tiempo entre lecturas desde el dashboard (`intervaloColor`, antes fijo en 100 ms). Lo que sigue es histórico: úsalo solo si los falsos reaparecen.

**Síntoma.** En carrera siguen apareciendo colores que no están en la pista, sobre todo **VERDE** y, en menor medida, **AZUL**.

**Lo que ya está hecho** (ver `FUNCIONAMIENTO.md`, secciones 5.6 y 6.1):

| Medida | Valor actual | Dónde |
|---|---|---|
| Ganancia del TCS34725 | 16x, integración 24 ms | `ESP32_S3_Esclavo.ino` |
| Brillo del LED del TCS | 255 | dashboard (`bTCS`) |
| Lectura del color | `intervaloColor` (100 ms por defecto; se ajusta en el dashboard) | `INTERVALO_RGB` en el ESP32, comando `I,<ms>` |
| Clasificación | por las 5 referencias guardadas (fondo, línea, rojo, verde, azul) | `clasificarColor()` |
| Peso del tono en lecturas oscuras | baja en proporción al brillo | `clasificarColor()` |
| Margen de error por canal | ±20 % en R, G, B y CLEAR | dashboard (`margenColor`) |
| Confirmación | 2 lecturas seguidas | dashboard (`confirmColor`) |
| Interruptor | botón LECTURA DE COLORES | dashboard (`colores`) |

**Primer paso: medir.** Antes de cambiar el algoritmo hacen falta datos reales:
1. Las cinco lecturas de referencia con la ganancia 16x: R, G, B y CLEAR de fondo, línea, rojo, verde y azul.
2. El **desvío** que muestra el dashboard (línea *Color más parecido*):
   - sobre cada marca real;
   - en los sitios donde aparecen los colores falsos.
3. Dónde salen los falsos: en la línea, en el fondo, en los bordes entre ambos, en las curvas, cerca de las marcas…

Con esos números se puede repetir el análisis de `RaspberryPi5/pruebas/analisis/analisis_ruido.py`, cambiando las referencias por las reales.

**Ideas por probar**, de menos a más trabajo:
- **Ajustar el margen y la confirmación** con los desvíos medidos: el margen por encima del de las marcas reales y por debajo del de las falsas; la confirmación a 3.
- **Registrar las lecturas en un archivo** (CSV en la Pi con R, G, B, CLEAR, resultado y hora) durante una carrera, para analizarlas después en el PC y ver exactamente qué lecturas dan los falsos.
- **Guardar la variación de cada referencia**, no solo su promedio: el mínimo y el máximo de cada canal mientras se captura. El margen de cada canal saldría de esa variación real en lugar de un % fijo.
- **Leer el color más a menudo**: ya se puede desde el dashboard (`intervaloColor`; el mínimo razonable es unos 30 ms por la integración de 24 ms). Así se puede pedir más confirmación sin perder marcas a velocidad alta.
- **Comparar solo el tono para los colores**, sin el CLEAR, si el falso viene de cambios de brillo: altura del sensor, vibración, sombras.
- **Revisar el montaje**: altura fija del sensor y protección contra la luz ambiente.

---

## 2. Giro de calibración: el carrito patina y no completa el giro

**Síntoma.** El giro de calibración (sección 5.5 de `FUNCIONAMIENTO.md`) no llegaba a la amplitud prevista: a PWM 180 las ruedas patinan sobre la superficie.

**Hecho en la actualización 2 (02/12/2026), falta probarlo en pista (sección 0b):**
- `calibVelocidad`, `calibTramo` y `calibKick` (golpe de arranque a PWM 255) se ajustan desde el dashboard, sin editar `cerebro.py` ni reiniciar.
- Si pasados `CALIB_CICLOS_MIN` ciclos aún no hay contraste, el tramo crece solo (×1,3 por ciclo, hasta 3 veces el configurado).
- El dashboard muestra *Último giro de calibración*: ciclos, tramo final y contraste, para saber qué valor dejar.

**Sigue pendiente, si lo anterior no basta:**
- **Girar hasta ver la línea en lugar de por tiempo**: cada lado gira hasta que el sensor exterior del lado contrario cruza la línea (sube y baja su lectura), con un tiempo máximo de seguridad. Así el resultado no depende de cuánto patine.
- **Mejorar el agarre**: neumáticos o ruedas, reparto de peso, limpieza de la pista.
- **Giroscopio** (hardware opcional): giro por ángulo en vez de por tiempo.

---

## 3. Reversa y perfil rápido: ajustar en pista

**Reversa.** Retrocede en línea recta 3 s, **siempre a la velocidad base del perfil normal** (aunque vaya en el rápido), y luego sigue con el perfil que llevaba. Se probó una reversa con PID y empeoró: no repetirla. Con el arreglo IR ~15 cm delante del eje, la marcha atrás recta tiende a desviarse; si aun a velocidad normal pierde la línea:
- Medir hacia qué lado se desvía y cuánto.
- Ajustar la velocidad base del perfil normal o el `balance` (trim).
- Acortar `ACCION_RETROCESO` solo si el enunciado lo permite (pide 3 s).

**Perfil rápido.** `frenoCurva` resta `frenoCurva × |error|` PWM a la base (sin bajar de la base normal). Empezar en 20 y subir de 10 en 10 hasta que no se salga en curvas. Si no basta, bajar `vBaseRapida` / `vMaxRapida` o subir Kd.

**Re-disparo.** Detenerse 10 s sobre una marca de 10 cm no debe volver a frenar. Si ocurriera, subir `COLOR_REARME` en `cerebro.py`.

---

## 4. Sensores exteriores: correctos

Con la última versión publicada, la memoria de bifurcaciones funciona bien: una marca se detecta cuando la lectura analógica está **por encima** del umbral (`ext > umbral`, en `pasoControl()` y en el dashboard). **No cambiar.**

---

## 5. Wi-Fi: probar en la Pi

Implementado el 04/11/2026 (`wifi.py`, `FUNCIONAMIENTO.md` sección 14). Solo se probó en simulación con un `nmcli` falso. En la Pi:
1. Instalar la regla polkit y el `seguidor.service` nuevo (README, Parte 7, pasos 2 y 3) y copiar `wifi.py`.
2. **Con red conocida**: arrancar y comprobar que la tarjeta Wi-Fi dice *Conectado a …* y que no aparece `Seguidor-Config`.
3. **Sin red conocida** (apagar el router u olvidar la red): a los ~45 s debe aparecer `Seguidor-Config`; con el móvil, abrir `http://10.42.0.1/` y comprobar que el carrito calibra y corre.
4. **Conectar** desde el hotspot con una contraseña errónea (debe volver el hotspot con el error) y con la correcta (debe quedar conectada y, tras `sudo reboot`, volver sola a esa red).
5. Con el carrito en marcha, los botones Wi-Fi deben estar deshabilitados.
6. Comprobar si la radio puede escanear con el hotspot arriba (**Actualizar lista**). Si no puede, la lista es la del arranque: es lo esperado.

Si algo falla, el log está en `journalctl -u seguidor -n 50` (líneas `-> Wi-Fi:` y `! Wi-Fi:`).

---

## 6. Mejoras pendientes de la revisión del 02/12/2026

Se harán de una en una (o en grupos pequeños), probando el carrito después de cada una. Orden propuesto:

**Actualización 3: banda muerta y arranque (ESP32 + Pi).** Ataca la reversa que no arranca y la inercia en la conducción (el giro de calibración ya tiene su golpe de arranque en la actualización 2).
- Arranque fuerte (180–200 PWM unos 80–100 ms) al ARRANCAR, tras la pausa por color y tras la reversa, y luego bajar.
- Compensar la banda muerta: mapear 1–255 a [banda muerta, 255].
- Probar decaimiento lento en el MX1508 (un pin fijo en alto y el otro con PWM invertido) en el esclavo.
- Frenar de verdad (ambos pines en alto) en la pausa de 10 s y en `PARADA` del giro, en vez de dejar rodar las ruedas.
- Velocidad y tiempos propios para el giro de bifurcación (hoy dependen del perfil activo).

**Actualización 4: registro de datos.** CSV en la Pi con S, error, M, color y hora, descargable desde el dashboard. Sirve para los falsos de color, para afinar el PID y para las gráficas del informe.

**Más adelante:**
- Failsafe del ESP32 de 200 ms a 80–100 ms, según la telemetría de la actualización 1.
- Banner rojo en el dashboard cuando falla el `fetch` (hoy solo escribe en la consola); parada física con el botón BOOT del DevKit (GPIO0).
- Derivada del PID con el dt real; error en float en vez de truncado a −4…4; memoria de bifurcación con 2 lecturas seguidas.
- TCS34725: leer C, R, G y B en una sola transacción de 8 bytes y comprobar `AVALID` (hipótesis: hoy las cuatro lecturas separadas pueden mezclar ciclos de integración y producir falsos de color); I2C a 400 kHz. Verificar con el datasheet.
- `ultimoTiempoPID += INTERVALO_PID` (o `micros()`) en el ESP32: hoy el periodo real es 10–11 ms.
- `seguidor.service` con `CPUSchedulingPolicy=fifo` o `Nice=-10` para reducir el jitter.
- Pruebas que faltan: checksum y tramas malas, pérdida de enlace y reinicio del ESP32, máquina de giro, tabla del error del PID, persistencia.
- Higiene: sacar `.claude/settings.local.json` del repositorio (`git rm --cached` y `.gitignore`); cambiar la clave por defecto del hotspot en `config.json`; validar `Content-Length` en `do_POST`.
- Hardware opcional: giroscopio (giros por ángulo), encoders (velocidad en lazo cerrado), medir la tensión de la batería.

---

## Cómo comprobar cambios sin el carrito

Las pruebas de simulación están en [`RaspberryPi5/pruebas/`](RaspberryPi5/pruebas/). Simulan las tramas del ESP32 y no necesitan hardware ni `pyserial`:

```
python RaspberryPi5/pruebas/ejecutar_pruebas.py
```

| Archivo | Qué comprueba |
|---|---|
| `prueba_calib.py` | Calibración de los sensores exteriores |
| `prueba_perfiles.py` | Perfiles de velocidad, PWM del giro de calibración y `frenoCurva` |
| `prueba_polaridad.py` | Polaridad de los sensores exteriores |
| `prueba_colores.py` | Acciones por color (detener 10 s, cambiar perfil, retroceder recto a velocidad normal) y que no se repita al detenerse sobre una marca |
| `prueba_conteo.py` | Conteo de segmentos rojo, verde y azul (una cuenta por marca, reinicio al ARRANCAR) y rechazo de cambios color-acción con el carrito en marcha |
| `prueba_referencias.py` | Clasificación por referencias y su guardado |
| `prueba_margen.py` | Margen de error y confirmación de los colores |
| `prueba_interruptor.py` | Botón de lectura de colores |
| `prueba_wifi.py` | Wi-Fi: hotspot sin red conocida, conectar (bien y con clave errónea), reintentos, bloqueo con el carrito en marcha |
| `prueba_calib_ajustable.py` | Giro de calibración ajustable: velocidad, tramo, golpe de arranque, límites, persistencia y que el giro se agrande solo cuando el carrito patina |
| `prueba_seguridad.py` | Parada por pérdida de línea (y que no cuente en giros, pausa y reversa), motivo de parada, guardado fuera del lock, rechazo de valores vacíos y telemetría del enlace |

En `RaspberryPi5/pruebas/analisis/` hay dos análisis que se ejecutan a mano y miden el comportamiento del clasificador ante el ruido:
- `analisis_ruido.py`: con las lecturas reales tomadas a 4x;
- `analisis_ganancia.py`: compara 4x con 16x.

Después de cambiar el clasificador de color o la calibración, ejecuta las pruebas. Si un cambio de comportamiento es intencionado, actualiza la prueba correspondiente.
