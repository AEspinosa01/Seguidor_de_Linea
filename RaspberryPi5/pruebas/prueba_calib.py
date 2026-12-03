# Calibración de los sensores exteriores con un giro de 3 vueltas de 360° en el sitio: umbrales, fallo por poco contraste,
# inicio fuera de la línea y cancelación. Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

ACCIONES = {"accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "RETROCEDER"}

def nuevo():
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    return c

def cerca(x, ancho):
    """¿x grados está a menos de `ancho` de un múltiplo de 180°?"""
    return abs((x + 90) % 180 - 90) < ancho

def simular(c, ganancia=1.0, contraste_izq=2500, contraste_der=2500, desfase=0.0, solo_delante=False, dur=30.0):
    """Carrito simulado girando a la izquierda sobre sí mismo. La línea pasa por el eje: el sensor central la ve
    a 0°, 180° y 360° (solo a 0° y 360° si solo hay línea delante) y cada sensor exterior la cruza dos veces
    por vuelta. ganancia < 1 simula las ruedas patinando. Devuelve (tiempo, grados girados)."""
    c.inicioCalibracion = 0.0  # mismo reloj que el simulador
    fi, t = 0.0, 0.0
    while t < dur:
        fase = fi + desfase
        centro = cerca(fase, 7) if not solo_delante else (fase % 360 < 7 or fase % 360 > 353)
        izq = 3000 - (contraste_izq if cerca(fase + 40, 8) else 0)
        der = 3000 - (contraste_der if cerca(fase - 40, 8) else 0)
        with c.lock:
            m = c.interpretarTrama(f"S,{izq},0,0,{int(centro)},0,0,{der}", t)
        if not c.calibrando: return t, fi
        fi += (m[1] - m[0]) * 0.01 * ganancia   # izq negativo y der positivo = gira a la izquierda
        t += 0.01
    return t, fi

# 1) Calibración correcta: una vuelta completa y los umbrales a mitad de camino
c = nuevo()
c.actualizar({"activo": "1", **ACCIONES}); assert not c.robotActivo, "INICIAR sin calibrar no debe arrancar"
c.actualizar({"calibrar": "1"}); assert c.calibrando
assert c.comandosPendientes[-1].startswith(b"N,0,0,255"), c.comandosPendientes
t, fi = simular(c)
print(f"OK: fin en {t:.2f}s, giró {fi:.0f}°, umbrales {c.umbralIzq}/{c.umbralDer}, resultado {c.resultadoCalibracion}")
assert c.calibracionValida and c.umbralIzq == 1750 and c.umbralDer == 1750 and c.resultadoCalibracion == "OK"
assert 1060 < fi < 1086, "debe dar 3 vueltas completas (1080°) y quedar casi donde empezó"
assert c.calibContadas == 6
c.actualizar({"activo": "1", **ACCIONES}); assert c.robotActivo and not c.calibracionValida
c.actualizar({"activo": "0"}); c.actualizar({"activo": "1", **ACCIONES}); assert not c.robotActivo, "segundo intento sin recalibrar"
# Guardar ajustes no pisa los umbrales calibrados
c.actualizar({"umbral": "100", "kp": "5"}); assert c.umbralesExteriores() == (1750, 1750)

# 2) Un sensor exterior sin contraste: la vuelta se completa pero falla, y se conservan los umbrales anteriores
c2 = nuevo(); c2.actualizar({"calibrar": "1"})
t, fi = simular(c2, contraste_der=200)
print(f"FALLA: fin en {t:.2f}s, giró {fi:.0f}°, resultado: {c2.resultadoCalibracion}")
assert not c2.calibracionValida and c2.umbralIzq is None and "poco contraste" in c2.resultadoCalibracion
assert 1060 < fi < 1086 and not c2.calibrando

# 3) Sin la línea bajo el sensor central al empezar: no gira y lo dice
c3 = nuevo(); c3.actualizar({"calibrar": "1"})
t, fi = simular(c3, desfase=60.0)
assert not c3.calibracionValida and not c3.calibrando and fi == 0 and "no ve la línea" in c3.resultadoCalibracion, c3.resultadoCalibracion

# 4) PARAR cancela
c4 = nuevo(); c4.actualizar({"calibrar": "1"})
with c4.lock: c4.interpretarTrama("S,3000,0,0,1,0,0,3000", 0.1)
c4.actualizar({"activo": "0"})
with c4.lock: m = c4.interpretarTrama("S,3000,0,0,1,0,0,3000", 0.2)
assert m == (0, 0) and c4.resultadoCalibracion == "CANCELADA"
# 5) Pérdida de enlace cancela
c5 = nuevo(); c5.actualizar({"calibrar": "1"}); c5.ultimaTramaSensores = 0.0
c5.vigilarEnlace(1.0); assert not c5.calibrando
# 6) Sin enlace no calibra
c6 = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json")); c6.actualizar({"calibrar": "1"}); assert not c6.calibrando
json.dumps(c.estado())
print("Todas las pruebas pasaron")
