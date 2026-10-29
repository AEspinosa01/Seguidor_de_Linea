# Clasificación de color por referencias: guardado, persistencia, versión y bordes línea/fondo.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json, random
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb
random.seed(1)

# Fondo blanco rojizo con LED a 255: el clasificador antiguo lo da como ROJO (el problema reportado)
REF = {"FONDO": (3700, 2550, 2100, 8300), "LINEA": (400, 300, 260, 900),
       "ROJO": (3500, 900, 800, 5000), "VERDE": (1200, 2600, 1500, 5200), "AZUL": (900, 1500, 2800, 5000)}
assert cb.identificarColor(*REF["FONDO"]) == "ROJO"

ruta = os.path.join(tempfile.mkdtemp(), "config.json")
c = cb.Cerebro(ruta); c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
def leer(v, t=0.0):
    with c.lock: c.interpretarTrama("C,%d,%d,%d,%d" % tuple(v), t)
    return c.colorDetectado

# Instalación nueva: sin referencias (se toman con la ganancia 16x desde el dashboard)
assert not c.clasificacionPorReferencias() and c.coloresRef == {} and c.brilloLED_TCS == 255
# Guardar referencias: promedia las últimas 5 lecturas
for clave, v in REF.items():
    for k in range(5): leer([x + (k - 2) * 10 for x in v])
    c.actualizar({"guardarColor": clave.lower()})
assert c.coloresRef["FONDO"] == list(REF["FONDO"]) and c.clasificacionPorReferencias()

ESPERADO = {"FONDO": "BLANCO / OTRO", "LINEA": "OSCURO / NEGRO", "ROJO": "ROJO", "VERDE": "VERDE", "AZUL": "AZUL"}
for clave, v in REF.items():
    for _ in range(200):  # ruido de ±8 %
        assert leer([int(x * random.uniform(0.92, 1.08)) for x in v]) == ESPERADO[clave], (clave)
print("Cada superficie con ruido ±8 %: OK")

def mezcla(a, b, f): return [int(x * f + y * (1 - f)) for x, y in zip(REF[a], REF[b])]
for f in [i / 20 for i in range(21)]:   # borde línea/fondo: nunca debe dar un color
    assert leer(mezcla("FONDO", "LINEA", f)) in ("BLANCO / OTRO", "OSCURO / NEGRO"), (f, leer(mezcla("FONDO", "LINEA", f)))
print("Borde línea/fondo (21 mezclas): nunca da color: OK")
for col in ("ROJO", "VERDE", "AZUL"):
    res = [leer(mezcla(col, "FONDO", f / 10)) for f in range(11)]
    print(f"  {col} -> fondo:", " ".join(r.split()[0][:5] for r in res))
    res = [leer(mezcla(col, "LINEA", f / 10)) for f in range(11)]
    print(f"  {col} -> línea:", " ".join(r.split()[0][:5] for r in res))
assert leer([int(x * 0.75) for x in REF["FONDO"]]) == "BLANCO / OTRO"   # fondo con algo de sombra
assert leer((5000, 3000, 2000, 9900)) == "SATURADO (BAJAR LED)"

# Persistencia y validación de config.json
d = cb.Cerebro(ruta); assert d.coloresRef == c.coloresRef
assert json.load(open(ruta))["versionReferencias"] == cb.VERSION_REFERENCIAS
# Referencias de la versión anterior (ganancia 4x, sin versión): se descartan
json.dump({"coloresRef": {k: list(v) for k, v in REF.items()}, "kp": 7}, open(ruta, "w"))
d = cb.Cerebro(ruta); assert d.coloresRef == {} and d.Kp == 7
json.dump({"coloresRef": {k: list(v) for k, v in REF.items()}, "versionReferencias": 1}, open(ruta, "w"))
d = cb.Cerebro(ruta); assert d.coloresRef == {}
json.dump({"versionReferencias": cb.VERSION_REFERENCIAS, "coloresRef": {"ROJO": [1, 2, 3], "MORADO": [1, 2, 3, 4], "AZUL": ["x", 1, 2, 3], "VERDE": [1, 2, 3, 4]}}, open(ruta, "w"))
d = cb.Cerebro(ruta); assert d.coloresRef == {"VERDE": [1, 2, 3, 4]} and not d.clasificacionPorReferencias()
assert d.clasificarColor(*REF["FONDO"]) == "ROJO"   # sin las cinco: clasificación automática

# Con el robot en marcha no se guardan; cambiar el brillo del LED las borra; Guardar con el mismo brillo no
antes = dict(c.coloresRef); c.robotActivo = True
c.actualizar({"guardarColor": "FONDO"}); c.actualizar({"borrarColores": "1"}); assert c.coloresRef == antes
c.robotActivo = False
c.actualizar({"bTCS": str(c.brilloLED_TCS), "kp": "20"}); assert c.coloresRef == antes
c.actualizar({"bTCS": "100"}); assert c.coloresRef == {}
c.coloresRef = antes; c.actualizar({"borrarColores": "1"}); assert c.coloresRef == {}
json.dumps(c.estado())
print("Todas las pruebas de referencias pasaron")
