# Análisis (no es una prueba): errores del clasificador con ruido y en los bordes entre superficies,
# con las lecturas reales tomadas a ganancia 4x.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, random, itertools
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import cerebro as cb
random.seed(2)
REF = {"ROJO": (280, 52, 55, 353), "AZUL": (55, 81, 92, 213), "VERDE": (60, 85, 45, 184),
       "FONDO": (343, 218, 168, 727), "LINEA": (33, 22, 18, 60)}
NOMBRE = {"FONDO": "BLANCO / OTRO", "LINEA": "OSCURO / NEGRO", "ROJO": "ROJO", "VERDE": "VERDE", "AZUL": "AZUL"}
print("Clasificación antigua (umbrales fijos):")
for k, v in REF.items(): print(f"  {k:6} -> {cb.identificarColor(*v)}")
c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "c.json")); c.coloresRef = {k: list(v) for k, v in REF.items()}
print("Por referencias, con ruido:")
for ruido in (0.05, 0.10, 0.15, 0.25):
    fallos = {}
    for k, v in REF.items():
        for _ in range(2000):
            m = [max(0, int(x * random.uniform(1 - ruido, 1 + ruido) + random.uniform(-4, 4))) for x in v]
            r = c.clasificarColor(*m)
            if r != NOMBRE[k]: fallos[(k, r)] = fallos.get((k, r), 0) + 1
    print(f"  ±{int(ruido*100)} % (+±4 cuentas): fallos {sum(fallos.values())}/10000", fallos or "")
print("Bordes (mezcla A -> B en pasos del 5 %); se marca si aparece un color que no es ni A ni B:")
malos = 0
for a, b in itertools.permutations(REF, 2):
    if a > b: continue
    seq = []
    for i in range(21):
        f = i / 20
        seq.append(c.clasificarColor(*[int(x * f + y * (1 - f)) for x, y in zip(REF[a], REF[b])]))
    ajenos = {s for s in seq if s not in (NOMBRE[a], NOMBRE[b])}
    if ajenos: malos += 1
    print(f"  {a:5}->{b:5}: {'⚠ ' + str(ajenos) if ajenos else 'ok'}")
print("Bordes con colores ajenos:", malos)
