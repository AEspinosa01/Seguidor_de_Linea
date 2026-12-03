# Detección de bifurcaciones en Y: una sola línea que se parte en dos con un hueco en el sensor central.
# Cuenta cada Y una vez, no cuenta rectas, curvas, cruces ni parpadeos, y no hace girar al carrito.
# Simulación sin hardware (sin ESP32 ni pyserial).
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

def nuevo(activo=False):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    if activo:
        c.calibracionValida = True
        c.actualizar({"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL"})
        assert c.robotActivo
    return c

def ver(c, patron, desde, hasta, paso=0.01):
    """Alimenta fotogramas S con ese patrón (izq, c.izq, centro, c.der, der) entre dos instantes."""
    t = desde
    while t < hasta - 1e-9:
        with c.lock: c.interpretarTrama("S,0,%d,%d,%d,%d,%d,0" % patron, t)
        t += paso
    return hasta

TRONCO, ENSANCHA, HUECO = (0, 0, 1, 0, 0), (0, 1, 1, 1, 0), (0, 1, 0, 1, 0)
UNA_RAMA = (0, 0, 0, 1, 0)

def pasar_y(c, t, hueco=HUECO, dur=0.15, tronco=0.3):
    t = ver(c, TRONCO, t, t + tronco)
    t = ver(c, ENSANCHA, t, t + 0.05)
    return ver(c, hueco, t, t + dur)

# --- Recta: no hay bifurcación ---
c = nuevo()
ver(c, TRONCO, 0.0, 2.0)
assert c.conteoBifurcaciones == 0
print("RECTA OK")

# --- Una Y: se cuenta una sola vez aunque el hueco dure mucho ---
c = nuevo()
t = pasar_y(c, 0.0)
assert c.conteoBifurcaciones == 1 and c.bifUltimoPatron == "0 1 0 1 0", (c.conteoBifurcaciones, c.bifUltimoPatron)
t = ver(c, HUECO, t, t + 1.0)
assert c.conteoBifurcaciones == 1
for patron, texto in (((1, 0, 0, 0, 1), "1 0 0 0 1"), ((1, 1, 0, 1, 1), "1 1 0 1 1")):   # otras formas del hueco
    c = nuevo(); pasar_y(c, 0.0, hueco=patron)
    assert c.conteoBifurcaciones == 1 and c.bifUltimoPatron == texto, texto
print("UNA Y OK")

# --- Dos Y seguidas: la segunda se cuenta cuando el hueco desapareció BIF_REARME segundos ---
c = nuevo()
t = pasar_y(c, 0.0)
t = ver(c, UNA_RAMA, t, t + 0.1)                     # sigue una rama, el hueco ya no está
t = pasar_y(c, t, tronco=0.1)
assert c.conteoBifurcaciones == 1, "demasiado pronto: sigue siendo la misma Y"
t = ver(c, UNA_RAMA, t, t + cb.BIF_REARME + 0.1)
t = pasar_y(c, t, tronco=0.1)
assert c.conteoBifurcaciones == 2
print("DOS Y OK")

# --- Lo que NO es una Y ---
c = nuevo()
ver(c, (1, 1, 1, 1, 1), 0.0, 0.5)                    # cruce / T: todos los sensores a la vez
ver(c, (1, 0, 1, 0, 1), 0.5, 1.0)                    # la línea de frente y marcas a los lados: el centro ve línea
ver(c, (1, 1, 0, 0, 0), 1.0, 1.5)                    # curva cerrada: línea solo a un lado
ver(c, (0, 0, 0, 1, 1), 1.5, 2.0)
ver(c, (0, 0, 0, 0, 0), 2.0, 3.0)                    # línea perdida
assert c.conteoBifurcaciones == 0
c = nuevo()                                          # un hueco sin tronco antes (venía de perder la línea)
ver(c, (0, 0, 0, 0, 0), 0.0, 2.0)
ver(c, HUECO, 2.0, 2.5)
assert c.conteoBifurcaciones == 0
c = nuevo()                                          # parpadeo del sensor central de 10 ms
ver(c, TRONCO, 0.0, 0.5); ver(c, HUECO, 0.5, 0.51); ver(c, TRONCO, 0.51, 1.0)
assert c.conteoBifurcaciones == 0
print("FALSOS POSITIVOS OK")

# --- Cuenta con el carrito parado (arrastrado a mano) y también en marcha; ARRANCAR pone a cero ---
c = nuevo()
assert not c.robotActivo
pasar_y(c, 0.0)
assert c.conteoBifurcaciones == 1
ver(c, UNA_RAMA, 0.6, 1.5)
c.calibracionValida = True
c.actualizar({"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL"})
assert c.robotActivo and c.conteoBifurcaciones == 0 and c.bifUltimoPatron == "-"
t = pasar_y(c, 2.0)
assert c.conteoBifurcaciones == 1
c.actualizar({"activo": "0"})
assert c.conteoBifurcaciones == 1, "se conserva al parar"
c.actualizar({"borrarBifurcaciones": "1"})
assert c.conteoBifurcaciones == 0 and c.bifUltimoPatron == "-"
print("PARADO, EN MARCHA Y A CERO OK")

# --- En marcha, el carrito no gira ni cambia nada: sigue con el PID ---
c = nuevo(activo=True); c.girosHabilitados = True
with c.lock: c.interpretarTrama("S,0,1,0,0,0,1,0", 1.0)              # intersección con los dos laterales
assert c.faseGiro is None
t = ver(c, TRONCO, 1.0, 1.3); t = ver(c, ENSANCHA, t, t + 0.05)
t = ver(c, HUECO, t, t + 0.1)
with c.lock: motores = c.interpretarTrama("S,0,0,1,0,1,0,0", t)
assert c.conteoBifurcaciones == 1 and c.faseGiro is None and c.robotActivo and motores is not None
print("SIN GIRO OK")

# --- No cuenta mientras calibra ---
c = nuevo(); c.actualizar({"calibrar": "1"}); assert c.calibrando
pasar_y(c, 0.0)
assert c.conteoBifurcaciones == 0
print("CALIBRANDO OK")

# --- /estado ---
c = nuevo(); pasar_y(c, 0.0)
e = c.estado()
assert e["bifurcaciones"] == 1 and e["bifPatron"] == "0 1 0 1 0" and "giros" in e
json.dumps(e)
print("Todas las pruebas de bifurcación Y pasaron")
