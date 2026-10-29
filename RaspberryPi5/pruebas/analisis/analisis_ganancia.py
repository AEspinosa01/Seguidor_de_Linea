# Análisis (no es una prueba): lecturas falsas con ganancia 4x frente a 16x, a igual ruido en cuentas.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, random
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")); import cerebro as cb
REF4 = {"ROJO": (280, 52, 55, 353), "AZUL": (55, 81, 92, 213), "VERDE": (60, 85, 45, 184),
        "FONDO": (343, 218, 168, 727), "LINEA": (33, 22, 18, 60)}
NOMBRE = {"FONDO": "BLANCO / OTRO", "LINEA": "OSCURO / NEGRO", "ROJO": "ROJO", "VERDE": "VERDE", "AZUL": "AZUL"}
for ganancia, factor in (("4x ", 1), ("16x", 4)):
    random.seed(3)
    ref = {k: [x * factor for x in v] for k, v in REF4.items()}
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "c.json")); c.coloresRef = ref
    for ruido_cuentas in (4, 8, 15):
        fallos = falsos = 0
        for k, v in ref.items():
            for _ in range(3000):
                r = c.clasificarColor(*[max(0, int(x * random.uniform(0.95, 1.05) + random.uniform(-ruido_cuentas, ruido_cuentas))) for x in v])
                if r != NOMBRE[k]:
                    fallos += 1
                    falsos += k in ("FONDO", "LINEA") and r in ("ROJO", "VERDE", "AZUL")
        print(f"ganancia {ganancia} | ±5 % y ±{ruido_cuentas:2} cuentas: errores {fallos:4}/15000, fondo/línea leídos como color: {falsos}")
print("Blanco con 16x: CLEAR ~", 727 * 4, "de 10240 (saturado a partir de 9800)")
