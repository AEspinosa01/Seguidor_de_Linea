# Giro de calibración de 3 vueltas de 360°: parámetros del dashboard, independencia del patinaje, tiempo máximo,
# pasadas por la línea y filtro de parpadeo del sensor. Simulación sin hardware (sin ESP32 ni pyserial).
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

def nuevo(vueltas=None):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    if vueltas is not None: c.actualizar({"calibVueltas": str(vueltas)})
    return c

def iniciar(c):
    c.actualizar({"calibrar": "1"}); assert c.calibrando
    c.inicioCalibracion = 0.0  # mismo reloj que las pruebas

def trama(c, t, centro=1, cizq=0, cder=0):
    with c.lock: return c.interpretarTrama(f"S,3000,0,{cizq},{centro},{cder},0,3000", t)

def cerca(x, ancho):
    return abs((x + 90) % 180 - 90) < ancho

def simular(c, ganancia=1.0, solo_delante=False, dur=40.0):
    """Mismo carrito simulado que en prueba_calib.py: ganancia < 1 = ruedas patinando."""
    c.inicioCalibracion = 0.0
    fi, t = 0.0, 0.0
    while t < dur:
        centro = cerca(fi, 7) if not solo_delante else (fi % 360 < 7 or fi % 360 > 353)
        izq = 3000 - (2500 if cerca(fi + 40, 8) else 0)
        der = 3000 - (2500 if cerca(fi - 40, 8) else 0)
        with c.lock:
            m = c.interpretarTrama(f"S,{izq},0,0,{int(centro)},0,0,{der}", t)
        if not c.calibrando: return t, fi
        fi += (m[1] - m[0]) * 0.01 * ganancia
        t += 0.01
    return t, fi

# --- Valores por defecto ---
c = nuevo()
assert (c.calibVelocidad, c.calibKickMs, c.calibGiroMaxMs, c.calibPasadas, c.calibVueltas) == (170, 150, 12000, 2, 3)
e = c.estado()
assert (e["calibVelocidad"], e["calibKick"], e["calibGiroMax"], e["calibPasadas"], e["calibVueltas"]) == (170, 150, 12000, 2, 3)
assert e["calibDetalle"] == "" and "calibTramo" not in e
iniciar(c)
assert trama(c, 0.0) == (-255, 255)      # siempre a la izquierda; empieza con el golpe de arranque...
assert trama(c, 0.1) == (-255, 255)
assert trama(c, 0.5) == (-170, 170)      # ...y sigue a calibVelocidad, mucho más lento
print("POR DEFECTO OK")

# --- Velocidad de giro: calibVelocidad, independiente del perfil activo y de sus velocidades ---
c = nuevo(); c.actualizar({"calibVelocidad": "150", "vBase": "90", "vMax": "100", "rapido": "0"})
assert not c.perfilRapido
iniciar(c)
assert trama(c, 0.5) == (-150, 150)
c = nuevo(); c.actualizar({"calibVelocidad": "230", "vBaseRapida": "240", "vMaxRapida": "250", "rapido": "1"})
iniciar(c)
assert trama(c, 0.5) == (-230, 230)
c = nuevo(); c.actualizar({"calibVelocidad": "100", "calibKick": "0"})
iniciar(c)
assert trama(c, 0.0) == (-100, 100)       # sin golpe de arranque
print("VELOCIDAD OK")

# --- Golpe de arranque: velocidad máxima del perfil rápido al empezar, luego la velocidad de giro ---
c = nuevo(); c.actualizar({"calibKick": "100"})
iniciar(c)
assert trama(c, 0.0) == (-255, 255) and trama(c, 0.05) == (-255, 255)
assert trama(c, 0.15) == (-170, 170) and trama(c, 0.9) == (-170, 170)
c = nuevo(); c.actualizar({"calibKick": "100", "vMaxRapida": "220"})
iniciar(c)
assert trama(c, 0.05) == (-220, 220)      # el golpe usa vMaxRapida
c = nuevo(); c.actualizar({"calibKick": "100", "vMaxRapida": "150", "calibVelocidad": "200"})
iniciar(c)
assert trama(c, 0.05) == (-200, 200)      # nunca por debajo de calibVelocidad
print("GOLPE DE ARRANQUE OK")

# --- Límites y persistencia ---
c = nuevo()
c.actualizar({"calibVelocidad": "10", "calibKick": "999", "calibGiroMax": "100", "calibPasadas": "0", "calibVueltas": "0"})
assert (c.calibVelocidad, c.calibKickMs, c.calibGiroMaxMs, c.calibPasadas, c.calibVueltas) == (100, 300, 2000, 1, 1)
c.actualizar({"calibVelocidad": "900", "calibKick": "-4", "calibGiroMax": "99999", "calibPasadas": "9", "calibVueltas": "9"})
assert (c.calibVelocidad, c.calibKickMs, c.calibGiroMaxMs, c.calibPasadas, c.calibVueltas) == (255, 0, 30000, 2, 5)
c.actualizar({"calibVelocidad": "140", "calibKick": "60", "calibGiroMax": "4000", "calibPasadas": "1", "calibVueltas": "2"})
d = cb.Cerebro(c.archivoConfig)
assert (d.calibVelocidad, d.calibKickMs, d.calibGiroMaxMs, d.calibPasadas, d.calibVueltas) == (140, 60, 4000, 1, 2)
error = c.actualizar({"calibGiroMax": "", "calibKick": "10"})
assert error and "calibGiroMax" in error and c.calibKickMs == 60   # vacío: se rechaza entero
print("PARÁMETROS OK")

# --- Da las 3 vueltas aunque patine: las vueltas se cuentan con el sensor, no con el reloj ---
tiempos = {}
for ganancia in (1.0, 0.5, 0.3):
    c = nuevo(); c.actualizar({"calibGiroMax": "30000"}); iniciar(c)
    t, fi = simular(c, ganancia=ganancia)
    assert c.calibracionValida, (ganancia, c.resultadoCalibracion)
    assert 1060 < fi < 1086, (ganancia, fi)
    tiempos[ganancia] = t
assert tiempos[0.5] > tiempos[1.0] * 1.8 and tiempos[0.3] > tiempos[1.0] * 3     # patinando tarda más, pero llega
detalle = c.estado()["calibDetalle"]
assert detalle.startswith("3 vueltas en ") and "contraste izq 2500 / der 2500" in detalle, detalle
print("SIN DEPENDER DEL PATINAJE OK (" + ", ".join(f"{g}: {t:.1f} s" for g, t in tiempos.items()) + ")")

# --- Tiempo máximo: si no completa la vuelta, falla y se detiene ---
c = nuevo(); iniciar(c)
t, fi = simular(c, ganancia=0.01, dur=60)            # casi no gira
assert not c.calibracionValida and abs(t - 12.0) < 0.05 and "no completó las 3 vueltas" in c.resultadoCalibracion
assert "0 de 6 pasadas" in c.resultadoCalibracion
c = nuevo(1); c.actualizar({"calibGiroMax": "2000"}); iniciar(c)
t, fi = simular(c, ganancia=0.2)                     # una vuelta necesita ~9 s
assert not c.calibracionValida and abs(t - 2.0) < 0.05
print("TIEMPO MÁXIMO OK")

# --- Pasadas por la línea: 2 con línea delante y detrás, 1 si solo hay delante (inicio de pista) ---
c = nuevo(1); c.actualizar({"calibPasadas": "1"}); iniciar(c)
t, fi = simular(c, solo_delante=True)
assert c.calibracionValida and 340 < fi < 366, (c.resultadoCalibracion, fi)
c = nuevo(1); iniciar(c)                             # 2 pasadas pero solo hay línea delante: da DOS vueltas (sigue midiendo bien)
t, fi = simular(c, solo_delante=True)
assert c.calibracionValida and 700 < fi < 730, fi
c = nuevo(1); c.actualizar({"calibPasadas": "1"}); iniciar(c)  # 1 pasada con línea detrás: se detiene a media vuelta
t, fi = simular(c)
assert 160 < fi < 185, fi
c = nuevo(2); iniciar(c)                             # número de vueltas ajustable: 2 vueltas = 720°
t, fi = simular(c)
assert c.calibracionValida and 700 < fi < 730 and c.calibContadas == 4, (fi, c.calibContadas)
c = nuevo(5); c.actualizar({"calibGiroMax": "30000"}); iniciar(c)
t, fi = simular(c)
assert c.calibracionValida and 1780 < fi < 1810, fi
print("PASADAS Y VUELTAS OK")

# --- Parpadeo del sensor central: una pérdida muy corta no cuenta como pasada ---
c = nuevo(1); iniciar(c)
trama(c, 0.00, centro=1)
trama(c, 0.05, centro=0)
trama(c, 0.06, centro=1)                             # 10 ms sin línea: parpadeo
assert c.calibContadas == 0
trama(c, 0.08, centro=0)
trama(c, 0.30, centro=1)                             # 220 ms sin línea: una pasada de verdad
assert c.calibContadas == 1 and c.calibrando
trama(c, 0.35, centro=0)
assert trama(c, 0.60, centro=1) == (0, 0) and c.calibContadas == 2 and not c.calibrando   # segunda pasada: vuelta completa
# Cualquiera de los tres sensores centrales cuenta como "ver la línea"
c = nuevo(); iniciar(c)
assert trama(c, 0.0, centro=0, cizq=1) == (-255, 255) and c.calibrando       # empieza con el central izquierdo en la línea
trama(c, 0.1, centro=0, cizq=0)
trama(c, 0.4, centro=0, cder=1); assert c.calibContadas == 1
print("PARPADEO Y SENSORES CENTRALES OK")

# --- Cada calibración empieza de cero ---
c = nuevo(); iniciar(c); simular(c)
assert c.calibContadas == 6 and c.estado()["calibDetalle"] != ""
c.actualizar({"calibrar": "1"})
assert c.calibContadas == 0 and c.calibViendo is None and c.estado()["calibDetalle"] == ""
print("REINICIO OK")

json.dumps(c.estado())
print("Todas las pruebas de calibración de 360° pasaron")
