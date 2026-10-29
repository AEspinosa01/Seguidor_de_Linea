# Botón de lectura de colores: desactivada no dispara acciones ni exige asignarlas.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import cerebro as cb
REF = {k: [x * 4 for x in v] for k, v in {"ROJO": (280, 52, 55, 353), "AZUL": (55, 81, 92, 213), "VERDE": (60, 85, 45, 184),
       "FONDO": (343, 218, 168, 727), "LINEA": (33, 22, 18, 60)}.items()}
ruta = os.path.join(tempfile.mkdtemp(), "c.json")
c = cb.Cerebro(ruta); assert c.coloresHabilitados
c.coloresRef = {k: list(v) for k, v in REF.items()}; c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
def C(v, t):
    with c.lock: c.interpretarTrama("C,%d,%d,%d,%d" % tuple(v), t)

# Desactivada: arranca sin acciones y los colores no hacen nada (pero se siguen leyendo)
c.actualizar({"colores": "0"}); assert not c.coloresHabilitados
c.calibracionValida = True; c.actualizar({"activo": "1"}); assert c.robotActivo
assert c.accionesColor == {"ROJO": None, "VERDE": None, "AZUL": None}
for t in (1.0, 1.1, 1.2): C(REF["ROJO"], t)
assert c.accionColor is None and c.colorDetectado == "ROJO" and c.ultimaAccion == "NINGUNA"
json.dumps(c.estado())
c.actualizar({"activo": "0"})

# Activada: vuelve a exigir las tres acciones y a disparar
c.actualizar({"colores": "1"}); c.calibracionValida = True
c.actualizar({"activo": "1"}); assert not c.robotActivo
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"}); assert c.robotActivo
C(REF["ROJO"], 2.0); C(REF["ROJO"], 2.1); assert c.accionColor == "DETENER"

# Desactivar en marcha: deja de disparar acciones nuevas
c.actualizar({"colores": "0"})
c.accionColor = None; c.colorBloqueado = None
for t in (9.0, 9.1, 9.2): C(REF["AZUL"], t)
assert c.accionColor is None

# Se guarda en config.json
assert cb.Cerebro(ruta).coloresHabilitados is False
print("Interruptor de lectura de colores OK")
