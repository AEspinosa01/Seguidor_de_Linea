# Polaridad de los sensores exteriores: la marca se lee por ENCIMA del umbral.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb
c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
c.umbralIzq, c.umbralDer = 2000, 2000
c.calibracionValida = True; c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"})
with c.lock:
    c.interpretarTrama("S,500,0,0,1,0,0,500", 1.0);  assert c.direccionProximoGiro == -1   # fondo: no cambia
    c.interpretarTrama("S,500,0,0,1,0,0,3500", 1.01); assert c.direccionProximoGiro == -1  # la marca debe verse seguida...
    c.interpretarTrama("S,500,0,0,1,0,0,3500", 1.03); assert c.direccionProximoGiro == 1   # ...y entonces: marca derecha (alta)
    c.interpretarTrama("S,3500,0,0,1,0,0,500", 1.04); assert c.direccionProximoGiro == 1
    c.interpretarTrama("S,3500,0,0,1,0,0,500", 1.06); assert c.direccionProximoGiro == -1  # marca izquierda (alta)
print("Polaridad OK")
