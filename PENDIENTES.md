# Pendientes

Estado del proyecto al 03/12/2026 (versión Raspberry Pi 5 + ESP32-S3; el resto de la tabla es del cierre del 04/11/2026). La documentación de cómo funciona cada parte está en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).

| Tema | Estado |
|---|---|
| Lectura de colores | ✅ Detecta los tres colores en pista tras bajar el intervalo de lectura (`intervaloColor`). Vigilar si reaparecen falsos (sobre todo VERDE y AZUL) |
| Re-disparo al detenerse sobre una marca | ✅ **Probado en pista con éxito (03/12/2026).** Corregido (el bloqueo no se libera durante la acción); falta confirmarlo en pista |
| Reversa | ✅ **Probado en pista con éxito (03/12/2026).** Recta, sin PID, siempre a la velocidad base del perfil normal; falta confirmar en pista que mantiene la línea |
| Control en perfil rápido | ✅ **Probado en pista con éxito (03/12/2026).** Se pierde algo de control; `frenoCurva` (0 = off) listo para ajustar en pista |
| Pausa por color | ✅ 5 s (era 10 s) y reversa de 1,5 s (era 3 s): el usuario las pidió proporcionales |
| Giro de calibración | 🔧 Actualización 2: gira **3 vueltas de 360° en el sitio** (las vueltas se cuentan con el sensor central, sin depender del patinaje); velocidad, golpe de arranque, tiempo máximo, pasadas y número de vueltas (3 por defecto) ajustables desde el dashboard; probada en simulación, falta probarla en pista (sección 0b) |
| Pérdida de línea en marcas de color (rama `linea-perdida-recto`) | ✅ **Probado en pista con éxito (03/12/2026).** Al perder la línea yendo centrado sigue recto `rectoPerdida` ms (300) sin corregir, en vez de virar de golpe; probado en simulación (`prueba_recto.py`), falta probarlo en pista. Ajustar `rectoPerdida` según lo larga que sea la marca |
| Bifurcación en Y: detector y contador | ✅ Confirmados en el carrito (02/12/2026, «funciona genial») |
| Bifurcación en Y: marca, velocidad mínima y toma de rama | ✅ **Probado en pista con éxito (03/12/2026).** Implementado y probado en simulación (`prueba_aproximacion.py`); falta probarlo en pista. Al ver la marca baja a `vMinima` (ajustar con la batería), en la Y toma la rama de la marca (izquierda por defecto) sin detenerse y recupera la velocidad. Botón DETECCIÓN DE BIFURCACIONES para activarlo. En la primera prueba contó Y sin parar (falsos positivos al avanzar): se endureció el detector (hueco fuerte/débil, `bifConfirm`, enfriamiento de 1 s, máscara solo con hueco) y el dashboard guarda los últimos eventos para diagnosticar. Circuito con ramas que se unen: la unión ya no se toma por marca (ignora el lado contrario hasta pasarla, `BIF_UNION_*`) y la aproximación lenta tiene tope ajustable (`bifAprox`, 3000 ms); falta probarlo en pista. Vigilar: que ya no cuente de más (`bifConfirm`), cuánto gira, si `vMinima` basta para no pararse, y que no ignore una marca contraria legítima (en ese caso mirar el estado "esperando la unión" y `bifEventos`) |
| Sensores exteriores (polaridad) | ✅ Correctos tal como están: marca = lectura por **encima** del umbral. No tocar |
| Wi-Fi: redes conocidas + hotspot | ✅ **Probado en pista con éxito (03/12/2026).** Implementado y probado en simulación (`prueba_wifi.py`); falta probarlo en la Pi (sección 5) |
| Conteo de segmentos rojo/verde/azul | ✅ **Probado en pista con éxito (03/12/2026).** Implementado y probado en simulación (`conteoColores`, tarjeta en el dashboard); falta confirmar en pista que cuenta cada marca una sola vez |
| Mensaje de error al cambiar color-acción en marcha | ✅ **Probado en pista con éxito (03/12/2026).** Implementado y probado en simulación (HTTP 409 + recuadro rojo); falta probarlo en el dashboard con el carrito real |
| Actualización 1 (02/12/2026): parada por pérdida de línea, motivo de parada, telemetría del enlace, guardado fuera del lock, rechazo de valores vacíos | ✅ **Probado en pista con éxito (03/12/2026).** Implementada y probada en simulación (`prueba_seguridad.py`); falta probarla en pista (sección 0) |
| Mejoras de la revisión del 02/12/2026 | 📋 Pendientes, se hacen por actualizaciones pequeñas probadas en pista (sección 6) |

---

## 0. Actualización 1: probar en pista

Solo cambia la Pi (`cerebro.py`, `dashboard.html`): **no hay que reprogramar el ESP32**. En la Pi (rama `actualizacion-1-seguridad`): `cd ~/Seguidor_de_Linea && git pull` y `sudo systemctl restart seguidor`. Para volver atrás: `git checkout main` y reiniciar el servicio.

Qué cambió en el comportamiento del carrito: **solo la parada por pérdida de línea** (por defecto 1000 ms; el resto es diagnóstico y robustez).

Comprobar, en este orden:
1. **Nada cambia con el carrito siguiendo la línea.** Calibrar y arrancar como siempre: misma conducción, colores, conteo y reversa. Si algo se ve distinto, avisar antes de seguir.
2. **Pérdida de línea.** Levantar el carrito de la pista en marcha, o ponerlo sobre fondo blanco: debe pararse a ~1 s y el dashboard debe decir *Motivo de la última parada: PÉRDIDA DE LÍNEA*. Con el campo en 0 no debe pararse.
3. **No dispara en falso.** Dar vueltas completas, con bifurcaciones y marcas de color (la pausa de 5 s y la reversa no cuentan). Si se detiene en un hueco legítimo de la pista, subir `perdidaLinea` en el dashboard o ponerla en 0 y anotar cuánto dura ese hueco.
4. **Motivo de parada.** PARAR debe dejar *PARAR MANUAL*; arrancar de nuevo lo limpia a *NINGUNO*.
5. **Telemetría.** Tras una vuelta, mirar el banner superior: lo esperado son 0 o muy pocas `tardías` y 0 `muy tardías`. **Anotar los números**: sirven para el informe y para decidir si el failsafe de 200 ms del ESP32 puede bajar.
6. **Guardar ajustes.** Borrar un campo del dashboard y pulsar *Guardar*: debe salir `Rechazado: Valor no numérico en: ...` y los valores no deben cambiar.

---

## 0b. Actualización 2: probar el giro de calibración de 360° en pista

Rama `actualizacion-2-calibracion` (incluye la actualización 1; **probar primero la sección 0**). Solo cambia la Pi, sin reprogramar el ESP32. En la Pi: `cd ~/Seguidor_de_Linea && git fetch origin && git checkout actualizacion-2-calibracion && git pull` y `sudo systemctl restart seguidor`. Para volver atrás: `git checkout actualizacion-1-seguridad` y reiniciar.

Ahora la calibración **gira 3 vueltas completas (360° cada una) a la izquierda sobre sí mismo** (motor derecho adelante, izquierdo atrás), no de lado a lado. Cuenta las veces que el sensor central vuelve a ver la línea: con línea delante y detrás son 2 pasadas por vuelta, 6 en total.

1. **Colocar el carrito**: sobre un tramo recto, con la línea bajo el sensor central y **línea también detrás** (pasadas = 2), con ~20 cm libres alrededor. Si el carrito está en el inicio de pista y solo hay línea delante, pon `calibPasadas` = 1 y guarda ajustes.
2. **Calibrar** y observar: debe dar 3 vueltas y quedar casi donde empezó. Mirar *Último giro de calibración*: tiempo de las vueltas y contraste izq/der. Anótalos.
3. **Si no termina** (`FALLÓ: no completó la vuelta ... X de Y pasadas`): sube `calibVelocidad` o `calibKick` (golpe de arranque). Si el carrito no estaba sobre la línea, lo dice y no gira.
4. **Si termina antes de tiempo** (media vuelta): hay línea detrás pero `calibPasadas` = 1. **Si da seis vueltas**: `calibPasadas` = 2 con línea solo delante. Para menos vueltas, baja `calibVueltas`.
5. **Si falla por poco contraste**: la vuelta fue completa pero un sensor exterior no distingue línea y fondo; revisar altura/sensibilidad de ese sensor.
6. **Repite 5 calibraciones seguidas** con tus mejores valores: todas deben salir OK. Anota los valores finales para el informe.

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

## 2. Giro de calibración: asegurar que mida siempre la línea negra

**Síntoma original.** El giro de lado a lado de la calibración (sección 5.5 de `FUNCIONAMIENTO.md`) no llegaba a la amplitud prevista: a PWM 180 las ruedas patinan y el sensor exterior no siempre cruzaba la línea.

**Hecho en la actualización 2 (02/12/2026), falta probarlo en pista (sección 0b):**
- El giro es ahora de **3 vueltas de 360° en el sitio** (`calibVueltas`), siempre a la izquierda. Los sensores exteriores barren toda la circunferencia y cruzan la línea sí o sí.
- La vuelta se cuenta con el sensor central (pasadas por la línea), así que no depende del patinaje; falla con mensaje si no empieza sobre la línea o si pasa `calibGiroMax`.
- La velocidad del giro es `calibVelocidad` (170) con un golpe de arranque inicial `calibKick` (150 ms, a la velocidad máxima del perfil rápido) porque el motor derecho no arranca con PWM bajo; `calibKick`, `calibGiroMax`, `calibPasadas` y `calibVueltas` se ajustan desde el dashboard, sin reiniciar. *Último giro de calibración* muestra el tiempo de la vuelta y el contraste.

**Sigue pendiente, si lo anterior no basta:**
- **Mejorar el agarre**: neumáticos o ruedas, reparto de peso, limpieza de la pista.
- Un giroscopio (MPU6050) daría los grados exactos, pero no se justifica si el conteo de pasadas funciona.

---

## 3. Reversa y perfil rápido: ajustar en pista

**Reversa.** Retrocede en línea recta 1,5 s, **siempre a la velocidad base del perfil normal** (aunque vaya en el rápido, o `velReversa` si se fijó), y luego sigue con el perfil que llevaba. Se probó una reversa con PID y empeoró: no repetirla (es inestable por geometría: el arreglo va delante del eje; solo un giroscopio daría el rumbo). La deriva siempre hacia el mismo lado se corrige en el dashboard con **Reversa: trim extra** (`balanceReversa`: si la parte delantera se va a la derecha, valor positivo; a la izquierda, negativo; probar de 5 en 5) y **Reversa: velocidad** (`velReversa`). Falta probarlo en pista. Si aun así pierde la línea:
- Medir hacia qué lado se desvía y cuánto.
- Ajustar la velocidad base del perfil normal o el `balance` (trim).
- `ACCION_RETROCESO` se acortó a 1,5 s (y la pausa a 5 s) a petición del usuario.

**Perfil rápido.** `frenoCurva` resta `frenoCurva × |error|` PWM a la base (sin bajar de la base normal). Empezar en 20 y subir de 10 en 10 hasta que no se salga en curvas. Si no basta, bajar `vBaseRapida` / `vMaxRapida` o subir Kd.

**Re-disparo.** Detenerse 5 s sobre una marca de 10 cm no debe volver a frenar. Si ocurriera, subir `COLOR_REARME` en `cerebro.py`.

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
- Frenar de verdad (ambos pines en alto) en la pausa de 5 s y en `PARADA` del giro, en vez de dejar rodar las ruedas.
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
| `prueba_colores.py` | Acciones por color (detener 5 s, cambiar perfil, retroceder recto a velocidad normal, con trim y velocidad propios de reversa) y que no se repita al detenerse sobre una marca |
| `prueba_conteo.py` | Conteo de segmentos rojo, verde y azul (una cuenta por marca, reinicio al ARRANCAR) y rechazo de cambios color-acción con el carrito en marcha |
| `prueba_referencias.py` | Clasificación por referencias y su guardado |
| `prueba_margen.py` | Margen de error y confirmación de los colores |
| `prueba_interruptor.py` | Botón de lectura de colores |
| `prueba_wifi.py` | Wi-Fi: hotspot sin red conocida, conectar (bien y con clave errónea), reintentos, bloqueo con el carrito en marcha |
| `prueba_calib_ajustable.py` | Giro de calibración de 360°: parámetros, golpe de arranque, límites, persistencia, independencia del patinaje, tiempo máximo, pasadas y filtro de parpadeo |
| `prueba_seguridad.py` | Parada por pérdida de línea (y que no cuente en giros, pausa y reversa), motivo de parada, guardado fuera del lock, rechazo de valores vacíos y telemetría del enlace |
| `prueba_bifurcacion.py` | Detector de bifurcaciones en Y: rectas, curvas, cruces y parpadeos no cuentan; cada Y cuenta una vez; cuenta con el carrito parado; ARRANCAR y PONER A CERO reinician; no gira |
| `prueba_aproximacion.py` | Marca negra → velocidad mínima → Y → rama del lado de la marca (izquierda por defecto) sin detenerse → velocidad normal; ruido, marca sin Y, `vMinima`, botón de activar/desactivar, carrito parado y ARRANCAR, circuito con ramas que se unen (unión ignorada, cola de la separación, tope de 10 s) y parámetro `bifAprox` |
| `prueba_recto.py` | Seguir recto al perder la línea yendo centrado: 300 ms sin corregir, luego el PID de siempre; si iba torcido corrige de inmediato; desactivable; contador, parámetro y parada por pérdida |

En `RaspberryPi5/pruebas/analisis/` hay dos análisis que se ejecutan a mano y miden el comportamiento del clasificador ante el ruido:
- `analisis_ruido.py`: con las lecturas reales tomadas a 4x;
- `analisis_ganancia.py`: compara 4x con 16x.

Después de cambiar el clasificador de color o la calibración, ejecuta las pruebas. Si un cambio de comportamiento es intencionado, actualiza la prueba correspondiente.
