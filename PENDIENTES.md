# Pendientes

Estado del proyecto al cierre de la sesión del 04/11/2026 (versión Raspberry Pi 5 + ESP32-S3). La documentación de cómo funciona cada parte está en [`RaspberryPi5/FUNCIONAMIENTO.md`](RaspberryPi5/FUNCIONAMIENTO.md).

| Tema | Estado |
|---|---|
| Lectura de colores | ✅ Detecta los tres colores en pista tras bajar el intervalo de lectura (`intervaloColor`). Vigilar si reaparecen falsos (sobre todo VERDE y AZUL) |
| Re-disparo al detenerse sobre una marca | 🔧 Corregido (el bloqueo no se libera durante la acción); falta confirmarlo en pista |
| Reversa | 🔧 Recta, sin PID, siempre a la velocidad base del perfil normal; falta confirmar en pista que mantiene la línea |
| Control en perfil rápido | 🔧 Se pierde algo de control; `frenoCurva` (0 = off) listo para ajustar en pista |
| Pausa por color | ✅ Pasó de 5 s a 10 s, como pide el enunciado |
| Giro de calibración | ❌ No completa el giro: a PWM 180 el carrito patina |
| Sensores exteriores (polaridad) | ✅ Correctos tal como están: marca = lectura por **encima** del umbral. No tocar |
| Wi-Fi: redes conocidas + hotspot | 🔧 Implementado y probado en simulación (`prueba_wifi.py`); falta probarlo en la Pi (sección 5) |
| Conteo de segmentos rojo/verde/azul | 🔧 Implementado y probado en simulación (`conteoColores`, tarjeta en el dashboard); falta confirmar en pista que cuenta cada marca una sola vez |
| Mensaje de error al cambiar color-acción en marcha | 🔧 Implementado y probado en simulación (HTTP 409 + recuadro rojo); falta probarlo en el dashboard con el carrito real |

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

**Síntoma.** El giro de calibración (sección 5.5 de `FUNCIONAMIENTO.md`) no llega a la amplitud prevista: a PWM 180 las ruedas patinan sobre la superficie.

**Cómo funciona ahora.** El giro va **por tiempo**, no por posición:
- `CALIB_VELOCIDAD = 180`: es el mínimo para vencer la inercia del carrito.
- `CALIB_TRAMO = 0.30` s por lado; cada ciclo es izquierda 1 tramo, derecha 2 tramos e izquierda 1 tramo.
- `CALIB_CICLOS_MIN = 2`, `CALIB_CICLOS_MAX = 6` y `CALIB_CONTRASTE_MIN = 600`.

Si el carrito patina, gira menos de lo que debería en ese tiempo, los sensores exteriores no llegan a cruzar la línea y la calibración se queda corta.

**Ideas por probar:**
- **Arranque fuerte y luego más suave**: 180 durante unos 100 ms para vencer la inercia y luego bajar (por ejemplo, a 120–140) para que las ruedas no patinen.
- **Girar hasta ver la línea en lugar de por tiempo**: cada lado gira hasta que el sensor exterior del lado contrario cruza la línea (sube y baja su lectura), con un tiempo máximo de seguridad. Así el resultado no depende de cuánto patine.
- **Alargar `CALIB_TRAMO`** para compensar el patinaje. Es lo más rápido, pero depende de la superficie.
- **Llevar `CALIB_VELOCIDAD` y `CALIB_TRAMO` al dashboard**, para ajustarlos sin editar `cerebro.py` ni reiniciar el servicio.
- **Mejorar el agarre**: neumáticos o ruedas, reparto de peso, limpieza de la pista.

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

En `RaspberryPi5/pruebas/analisis/` hay dos análisis que se ejecutan a mano y miden el comportamiento del clasificador ante el ruido:
- `analisis_ruido.py`: con las lecturas reales tomadas a 4x;
- `analisis_ganancia.py`: compara 4x con 16x.

Después de cambiar el clasificador de color o la calibración, ejecuta las pruebas. Si un cambio de comportamiento es intencionado, actualiza la prueba correspondiente.
