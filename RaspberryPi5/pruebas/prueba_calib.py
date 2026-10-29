# Calibración de los sensores exteriores: giro, umbrales, fallo por poco contraste y cancelación.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

def nuevo():
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    return c

def simular(c, contraste_izq=2500, contraste_der=2500, dur=20.0):
    # Ángulo simulado: integra el giro; cada sensor ve "negro" (valor bajo) al cruzar la línea
    angulo, t, salida = 0.0, 0.0, None
    c.inicioCalibracion = 0.0  # mismo reloj que el simulador
    while t < dur:
        izq = 3000 - (contraste_izq if angulo > 10 else 0)   # gira a la derecha -> cruza el izquierdo
        der = 3000 - (contraste_der if angulo < -10 else 0)  # gira a la izquierda -> cruza el derecho
        with c.lock:
            m = c.interpretarTrama(f"S,{izq},0,0,1,0,0,{der}", t)
        if not c.calibrando and m == (0, 0) and t > 0: return t, angulo
        angulo += (m[0] - m[1]) * 0.01   # izq>der = gira a la derecha
        t += 0.01
    return t, angulo

# 1) Calibración correcta
c = nuevo()
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"}); assert not c.robotActivo, "INICIAR sin calibrar no debe arrancar"
c.actualizar({"calibrar": "1"}); assert c.calibrando
assert c.comandosPendientes[-1].startswith(b"N,0,0,255"), c.comandosPendientes
t, ang = simular(c)
print(f"OK: fin en {t:.2f}s, ciclos {c.ciclosCalibracion}, angulo final {ang:.1f}, umbrales {c.umbralIzq}/{c.umbralDer}, resultado {c.resultadoCalibracion}")
assert c.calibracionValida and c.umbralIzq == 1750 and c.umbralDer == 1750 and abs(ang) <= 2 * cb.CALIB_VELOCIDAD * 0.01 + 1e-9
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"}); assert c.robotActivo and not c.calibracionValida
c.actualizar({"activo": "0"}); c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"}); assert not c.robotActivo, "segundo intento sin recalibrar"
# Guardar ajustes no pisa los umbrales calibrados
c.actualizar({"umbral": "100", "kp": "5"}); assert c.umbralesExteriores() == (1750, 1750)

# 2) Sensor derecho sin contraste -> falla tras CICLOS_MAX y conserva umbrales anteriores
c2 = nuevo(); c2.actualizar({"calibrar": "1"})
t, _ = simular(c2, contraste_der=200)
print(f"FALLA: fin en {t:.2f}s, ciclos {c2.ciclosCalibracion}, resultado: {c2.resultadoCalibracion}")
assert not c2.calibracionValida and c2.umbralIzq is None and c2.ciclosCalibracion == cb.CALIB_CICLOS_MAX

# 3) PARAR cancela
c3 = nuevo(); c3.actualizar({"calibrar": "1"})
with c3.lock: c3.interpretarTrama("S,3000,0,0,1,0,0,3000", 0.1)
c3.actualizar({"activo": "0"})
with c3.lock: m = c3.interpretarTrama("S,3000,0,0,1,0,0,3000", 0.2)
assert m == (0, 0) and c3.resultadoCalibracion == "CANCELADA"
# 4) Pérdida de enlace cancela
c4 = nuevo(); c4.actualizar({"calibrar": "1"}); c4.ultimaTramaSensores = 0.0
c4.vigilarEnlace(1.0); assert not c4.calibrando
# 5) Sin enlace no calibra
c5 = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json")); c5.actualizar({"calibrar": "1"}); assert not c5.calibrando
import json; json.dumps(c.estado())
print("Todas las pruebas pasaron")
