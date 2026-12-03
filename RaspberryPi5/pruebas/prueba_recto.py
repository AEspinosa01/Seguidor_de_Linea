# Al perder la línea de golpe (p. ej. en una marca de color) yendo centrado, el carrito sigue RECTO sin
# corregir durante rectoPerdida ms; si ya iba torcido, o pasado ese tiempo, el PID sigue como siempre.
# Simulación sin hardware (sin ESP32 ni pyserial).
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

def nuevo(**params):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    c.calibracionValida = True
    args = {"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL", "balance": "0"}
    args.update(params)
    c.actualizar(args)
    assert c.robotActivo
    return c

def paso(c, patron, t):
    with c.lock: return c.interpretarTrama("S,0,%d,%d,%d,%d,%d,0" % patron, t)

def ver(c, patron, desde, hasta, paso_t=0.01):
    t, m = desde, None
    while t < hasta - 1e-9:
        m = paso(c, patron, t); t += paso_t
    return m

CENTRO, DERECHA2, DERECHA4, PERDIDA = (0, 0, 1, 0, 0), (0, 0, 0, 1, 0), (0, 0, 0, 0, 1), (0, 0, 0, 0, 0)
# Errores: CENTRO = 0, DERECHA2 = 2 (cDer), DERECHA4 = 4 (lateral derecho)

# --- Por defecto: 300 ms, dentro de los parámetros ---
c = nuevo()
assert c.tiempoRectoPerdida == 300 and c.estado()["rectoPerdida"] == 300 and c.estado()["rectosSinLinea"] == 0
base = c.velocidadesPerfil()[0]

# --- Iba torcido (error 2) y pierde la línea: recto 300 ms, sin corregir ---
c = nuevo()
ver(c, DERECHA2, 0.0, 0.5)
assert c.ultimoError == 2
m = paso(c, PERDIDA, 0.50)
assert m == (base, base), m                           # ni un PWM de corrección
assert c.error == 0 and c.correccionPID == 0 and c.ultimoError == 2   # el último error se conserva
assert ver(c, PERDIDA, 0.51, 0.79) == (base, base)    # sigue recto hasta los 300 ms
m = ver(c, PERDIDA, 0.80, 0.85)
assert m != (base, base), m                           # pasado el tiempo, vuelve el PID de siempre (hacia la derecha)
assert m[0] > m[1] and c.rectosSinLinea == 1
print("RECTO Y LUEGO PID OK")

# --- Recupera la línea durante el tramo recto: sigue normal y la próxima pérdida vuelve a contar ---
c = nuevo()
ver(c, DERECHA2, 0.0, 0.5)
assert ver(c, PERDIDA, 0.5, 0.6) == (base, base)
m = ver(c, CENTRO, 0.6, 0.7)
assert c.inicioRecto is None and c.error == 0
ver(c, DERECHA2, 0.7, 0.8)
assert ver(c, PERDIDA, 0.8, 0.9) == (base, base) and c.rectosSinLinea == 2
print("RECUPERA LA LÍNEA OK")

# --- Ya iba muy torcido (error 4): se salió de verdad, corrige de inmediato como antes ---
c = nuevo()
ver(c, DERECHA4, 0.0, 0.5)
assert c.ultimoError == 4
m = paso(c, PERDIDA, 0.50)
assert m != (base, base) and m[0] > m[1] and c.rectosSinLinea == 0, m
print("MUY TORCIDO OK")

# --- Desactivado (0): comportamiento de antes ---
c = nuevo(rectoPerdida="0")
ver(c, DERECHA2, 0.0, 0.5)
m = paso(c, PERDIDA, 0.50)
assert m != (base, base) and c.rectosSinLinea == 0
print("DESACTIVADO OK")

# --- Con la compensación de motores (balance) sigue recto con esa compensación ---
c = nuevo(balance="6")
ver(c, DERECHA2, 0.0, 0.5)
assert paso(c, PERDIDA, 0.50) == (base + 6, base - 6)
print("BALANCE OK")

# --- La parada por pérdida de línea sigue funcionando pasado perdidaLinea ---
c = nuevo()
ver(c, CENTRO, 0.0, 0.5)
ver(c, PERDIDA, 0.5, 1.55)
assert not c.robotActivo and "PÉRDIDA DE LÍNEA" in c.motivoParada
print("PARADA POR PÉRDIDA OK")

# --- Se pone a cero al ARRANCAR y no cuenta con el carrito parado ---
c = nuevo()
ver(c, DERECHA2, 0.0, 0.5); ver(c, PERDIDA, 0.5, 0.6)
assert c.rectosSinLinea == 1
c.actualizar({"activo": "0"})
ver(c, DERECHA2, 1.0, 1.5); ver(c, PERDIDA, 1.5, 1.6)
assert c.rectosSinLinea == 1 and c.inicioRecto is None
c.calibracionValida = True
c.actualizar({"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL"})
assert c.rectosSinLinea == 0
print("CONTADOR OK")

# --- Parámetro: límites, persistencia y rechazo de vacíos ---
c = nuevo()
c.actualizar({"rectoPerdida": "99999"}); assert c.tiempoRectoPerdida == 2000
c.actualizar({"rectoPerdida": "-5"}); assert c.tiempoRectoPerdida == 0
c.actualizar({"rectoPerdida": "450"})
assert cb.Cerebro(c.archivoConfig).tiempoRectoPerdida == 450
error = c.actualizar({"rectoPerdida": "", "kp": "9"})
assert error and "rectoPerdida" in error and c.tiempoRectoPerdida == 450
print("PARÁMETRO OK")

json.dumps(c.estado())
print("Todas las pruebas de línea perdida y recto pasaron")
