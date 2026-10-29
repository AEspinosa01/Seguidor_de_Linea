# Margen de error por canal y confirmación por lecturas seguidas de los colores.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, random, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import cerebro as cb
random.seed(4)
# Referencias aproximadas a ganancia 16x (lecturas reales a 4x multiplicadas por 4)
REF = {k: [x * 4 for x in v] for k, v in {"ROJO": (280, 52, 55, 353), "AZUL": (55, 81, 92, 213), "VERDE": (60, 85, 45, 184),
       "FONDO": (343, 218, 168, 727), "LINEA": (33, 22, 18, 60)}.items()}
ruta = os.path.join(tempfile.mkdtemp(), "c.json")
c = cb.Cerebro(ruta); c.coloresRef = {k: list(v) for k, v in REF.items()}
assert (c.margenColor, c.confirmColor) == (20, 2)

# Dentro y fuera del margen
v = REF["VERDE"]
assert c.clasificarColor(*v) == "VERDE" and c.desvioColor == 0
assert c.clasificarColor(*[int(x * 1.15) for x in v]) == "VERDE" and c.desvioColor == 15
fuera = list(v); fuera[2] = int(v[2] * 1.3)   # solo el azul del verde se desvía un 30 %
assert c.clasificarColor(*fuera) == cb.FUERA_DE_MARGEN and c.colorMasParecido == "VERDE" and c.desvioColor == 30
c.margenColor = 35; assert c.clasificarColor(*fuera) == "VERDE"; c.margenColor = 20
assert c.clasificarColor(*REF["FONDO"]) == "BLANCO / OTRO" and c.clasificarColor(*REF["LINEA"]) == "OSCURO / NEGRO"

# Lecturas "raras" (mezclas al azar de las cinco superficies, como en bordes y transiciones):
# el vecino más cercano solo las asigna a un color; con el margen, casi todas quedan fuera
nn = conMargen = 0
for _ in range(20000):
    pesos = [random.random() ** 3 for _ in REF]; total = sum(pesos)
    m = [int(sum(p * REF[k][i] for p, k in zip(pesos, REF)) / total) for i in range(4)]
    c.margenColor = 1000; a = c.clasificarColor(*m)
    c.margenColor = 20;   b = c.clasificarColor(*m)
    nn += a in ("ROJO", "VERDE", "AZUL"); conMargen += b in ("ROJO", "VERDE", "AZUL")
print(f"Mezclas al azar leídas como color: sin margen {nn}/20000, con margen 20 % {conMargen}/20000")
assert conMargen < nn / 3

# Las superficies reales con ruido de ±8 % siguen reconociéndose
for k, v in REF.items():
    for _ in range(1000):
        r = c.clasificarColor(*[int(x * random.uniform(0.92, 1.08)) for x in v])
        assert r == cb.COLORES_REFERENCIA[k], (k, r)
print("Superficies con ruido ±8 %: OK")

# Confirmación: hacen falta 2 lecturas seguidas del mismo color
c.esp32Detectado = True; c.ultimaTramaSensores = 0.0; c.calibracionValida = True
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "DETENER", "accionAzul": "DETENER"}); assert c.robotActivo
def C(v, t):
    with c.lock: c.interpretarTrama("C,%d,%d,%d,%d" % tuple(v), t)
C(REF["VERDE"], 1.0); assert c.accionColor is None            # 1 lectura: no
C(REF["FONDO"], 1.1); C(REF["VERDE"], 1.2); assert c.accionColor is None   # verde, fondo, verde: no
C(fuera, 1.3); assert c.accionColor is None                    # fuera de margen no cuenta
C(REF["VERDE"], 1.4); C(REF["VERDE"], 1.5); assert c.accionColor == "DETENER" and c.ultimaAccion.startswith("VERDE")
c.actualizar({"activo": "0"})
c.confirmColor = 1; c.calibracionValida = True
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "DETENER", "accionAzul": "DETENER"})
C(REF["AZUL"], 2.0); assert c.accionColor == "DETENER"         # con 1, una lectura basta

# Parámetros: rangos, guardado y estado
c.actualizar({"margenColor": "500", "confirmColor": "9"}); assert (c.margenColor, c.confirmColor) == (100, 5)
c.actualizar({"margenColor": "0", "confirmColor": "0"}); assert (c.margenColor, c.confirmColor) == (1, 1)
c.actualizar({"margenColor": "25", "confirmColor": "3"})
d = cb.Cerebro(ruta); assert (d.margenColor, d.confirmColor) == (25, 3)
e = c.estado(); assert e["margenColor"] == 25 and e["colorMasParecido"] in ("ROJO", "VERDE", "AZUL"); json.dumps(e)
print("Todas las pruebas de margen y confirmación pasaron")
