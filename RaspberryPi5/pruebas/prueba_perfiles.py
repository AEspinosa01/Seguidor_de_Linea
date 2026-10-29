# Perfiles de velocidad normal y rápido, y giro de calibración a CALIB_VELOCIDAD sin recorte.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

ruta = os.path.join(tempfile.mkdtemp(), "config.json")
# config.json antiguo, sin las claves nuevas: deben salir los valores por defecto
json.dump({"vBase": 150, "vMax": 190}, open(ruta, "w"))
c = cb.Cerebro(ruta); c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
assert (c.velocidadBase, c.velocidadMax, c.velocidadBaseRapida, c.velocidadMaxRapida, c.perfilRapido) == (150, 190, 200, 255, False)

# Calibración a 180 aunque vMax del perfil sea menor
c.velocidadMax = 100
c.actualizar({"calibrar": "1"}); c.inicioCalibracion = 0.0
with c.lock: m = c.interpretarTrama("S,3000,0,0,1,0,0,3000", 0.05)
assert m == (-180, 180), m
c.actualizar({"activo": "0"}); c.velocidadMax = 190

def correr(c):
    c.calibracionValida = True; c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"}); assert c.robotActivo
    with c.lock:
        recto = c.interpretarTrama("S,3000,0,0,1,0,0,3000", 1.0)
        curva = c.interpretarTrama("S,3000,0,0,0,0,1,3000", 1.01)   # línea a la derecha -> satura
        c.iniciarGiro(-1, 2.0); giro = c.interpretarTrama("S,3000,0,0,0,0,0,3000", 2.2)  # fase AVANCE
    c.actualizar({"activo": "0"})
    return recto, curva, giro

print("normal:", correr(c))
assert correr(c)[0] == (150, 150) and correr(c)[1][0] == 190 and correr(c)[2] == (150, 150)
c.actualizar({"rapido": "1", "vBaseRapida": "210", "vMaxRapida": "300"})   # 300 se recorta a 255
print("rápido:", correr(c))
assert correr(c) == ((210, 210), (255, 82), (210, 210)), correr(c)

# Persistencia
d = cb.Cerebro(ruta)
assert (d.perfilRapido, d.velocidadBaseRapida, d.velocidadMaxRapida, d.velocidadBase) == (True, 210, 255, 150)
e = d.estado(); assert e["rapido"] and e["vBaseRapida"] == 210 and e["vMaxRapida"] == 255
print("Perfiles OK")
