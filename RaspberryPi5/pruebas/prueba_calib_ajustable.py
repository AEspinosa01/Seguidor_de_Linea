# Giro de calibración ajustable desde el dashboard: velocidad, tramo y golpe de arranque, y un giro
# que se agranda solo cuando el carrito patina y no llega a cruzar la línea.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

def nuevo():
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    return c

def iniciar(c):
    c.actualizar({"calibrar": "1"}); assert c.calibrando
    c.inicioCalibracion = 0.0  # mismo reloj que las pruebas

def motores(c, t):
    with c.lock: return c.interpretarTrama("S,3000,0,0,1,0,0,3000", t)

def simular(c, ganancia=1.0, dur=30.0):
    """Gira el carrito simulado; ganancia < 1 simula las ruedas patinando (gira menos de lo ordenado)."""
    angulo, t = 0.0, 0.0
    while t < dur:
        izq = 3000 - (2500 if angulo > 10 else 0)    # gira a la derecha -> cruza el izquierdo
        der = 3000 - (2500 if angulo < -10 else 0)   # gira a la izquierda -> cruza el derecho
        with c.lock:
            m = c.interpretarTrama(f"S,{izq},0,0,1,0,0,{der}", t)
        if not c.calibrando and m == (0, 0) and t > 0: return t, angulo
        angulo += (m[0] - m[1]) * 0.01 * ganancia
        t += 0.01
    return t, angulo

# --- Valores por defecto: el mismo giro de siempre ---
c = nuevo()
assert (c.calibVelocidad, c.calibTramoMs, c.calibKickMs) == (180, 300, 0)
e = c.estado()
assert (e["calibVelocidad"], e["calibTramo"], e["calibKick"]) == (180, 300, 0) and e["calibDetalle"] == ""
iniciar(c)
assert motores(c, 0.05) == (-180, 180)      # izquierda
assert motores(c, 0.35) == (180, -180)      # derecha
assert motores(c, 0.95) == (-180, 180)      # izquierda otra vez
print("POR DEFECTO OK")

# --- Velocidad y tramo ajustables ---
c = nuevo()
assert c.actualizar({"calibVelocidad": "220", "calibTramo": "500"}) is None
iniciar(c)
assert motores(c, 0.05) == (-220, 220)
assert motores(c, 0.4) == (-220, 220)       # el primer tramo ya dura 0,5 s
assert motores(c, 0.6) == (220, -220)
assert motores(c, 1.4) == (220, -220)       # la derecha dura 2 x 0,5 s: hasta los 1,5 s
assert motores(c, 1.6) == (-220, 220)
print("VELOCIDAD Y TRAMO OK")

# --- Golpe de arranque: PWM máximo al principio de cada tramo, luego la velocidad normal ---
c = nuevo(); c.actualizar({"calibKick": "100"})
iniciar(c)
assert motores(c, 0.05) == (-255, 255)      # golpe al arrancar
assert motores(c, 0.15) == (-180, 180)      # luego la velocidad de giro
assert motores(c, 0.32) == (255, -255)      # golpe al cambiar de sentido
assert motores(c, 0.45) == (180, -180)
assert motores(c, 0.85) == (180, -180)
assert motores(c, 0.92) == (-255, 255)      # vuelve a la izquierda (empieza a los 0,9 s): golpe otra vez
assert motores(c, 1.05) == (-180, 180)
print("GOLPE DE ARRANQUE OK")

# --- Límites y persistencia de los parámetros ---
c = nuevo()
c.actualizar({"calibVelocidad": "10", "calibTramo": "5000", "calibKick": "999"})
assert (c.calibVelocidad, c.calibTramoMs, c.calibKickMs) == (100, 1500, 300)
c.actualizar({"calibVelocidad": "900", "calibTramo": "1", "calibKick": "-4"})
assert (c.calibVelocidad, c.calibTramoMs, c.calibKickMs) == (255, 100, 0)
c.actualizar({"calibVelocidad": "200", "calibTramo": "400", "calibKick": "60"})
d = cb.Cerebro(c.archivoConfig)
assert (d.calibVelocidad, d.calibTramoMs, d.calibKickMs) == (200, 400, 60)
error = c.actualizar({"calibTramo": "", "calibVelocidad": "150"})
assert error and "calibTramo" in error and c.calibVelocidad == 200   # vacío: se rechaza entero
print("PARÁMETROS OK")

# --- Con el giro por defecto y sin patinar, acaba igual que antes (en el ciclo 2, sin agrandar el giro) ---
c = nuevo(); iniciar(c)
t, ang = simular(c)
assert c.calibracionValida and c.ciclosCalibracion == 2 and abs(t - 2.4) < 0.05
assert c.calibTramoActual == 0.30 and abs(ang) <= 2 * 180 * 0.01 + 1e-9
assert "2 ciclos" in c.estado()["calibDetalle"] and "300 ms" in c.estado()["calibDetalle"]
print("SIN PATINAR: IGUAL QUE ANTES OK")

# --- Patinando: el giro se agranda solo y la calibración sale bien ---
c = nuevo(); iniciar(c)
t, ang = simular(c, ganancia=0.08)           # con el tramo de 0,30 s el sensor nunca cruza la línea
assert c.calibracionValida, c.resultadoCalibracion
assert c.ciclosCalibracion == 3 and c.calibTramoActual > 0.30
assert abs(ang) < 3                          # y acaba donde empezó
detalle = c.estado()["calibDetalle"]
assert "3 ciclos" in detalle and "390 ms" in detalle, detalle
print(f"PATINANDO: SE AGRANDA OK ({detalle})")

# --- Si ni así hay contraste, falla en CICLOS_MAX y el giro no pasa de 3 veces el tramo ---
c = nuevo(); iniciar(c)
t, ang = simular(c, ganancia=0.001)
assert not c.calibracionValida and c.ciclosCalibracion == cb.CALIB_CICLOS_MAX
assert c.calibTramoActual <= 0.30 * cb.CALIB_TRAMO_MAX_FACTOR + 1e-9
assert t < 15 and "FALLÓ" in c.resultadoCalibracion
assert "6 ciclos" in c.estado()["calibDetalle"]
print(f"FALLA DE TODAS FORMAS: {t:.1f} s, tramo final {c.calibTramoActual*1000:.0f} ms OK")

# --- Cada calibración empieza con el giro original, no con el agrandado de la anterior ---
c.actualizar({"calibrar": "1"}); c.inicioCalibracion = 0.0
assert c.calibTramoActual == 0.30 and c.estado()["calibDetalle"] == ""
assert motores(c, 0.35) == (180, -180)
print("REINICIO POR CALIBRACIÓN OK")

json.dumps(c.estado())
print("Todas las pruebas de calibración ajustable pasaron")
