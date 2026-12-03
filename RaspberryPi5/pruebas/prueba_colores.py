# Acciones por color (DETENER, PERFIL, RETROCEDER): disparo, rearme, retroceso y cancelación.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

ROJO, VERDE, AZUL, FONDO = "C,3000,500,500,4000", "C,500,3000,500,4000", "C,500,800,3000,4000", "C,1000,1000,1000,50"
assert cb.identificarColor(*[int(x) for x in ROJO[2:].split(",")]) == "ROJO"
assert cb.identificarColor(*[int(x) for x in VERDE[2:].split(",")]) == "VERDE"
assert cb.identificarColor(*[int(x) for x in AZUL[2:].split(",")]) == "AZUL"

def nuevo(rojo="DETENER", verde="PERFIL", azul="RETROCEDER"):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    c.velocidadBase, c.velocidadMax, c.velocidadBaseRapida, c.velocidadMaxRapida = 180, 220, 200, 255
    c.coloresRef = {"ROJO": [3000, 500, 500, 4000], "VERDE": [500, 3000, 500, 4000], "AZUL": [500, 800, 3000, 4000],
                    "FONDO": [1000, 1000, 1000, 50], "LINEA": [10, 10, 10, 5]}
    c.confirmColor = 1  # Estas pruebas son de la lógica de acciones; la confirmación se prueba aparte
    c.calibracionValida = True
    c.actualizar({"activo": "1", "accionRojo": rojo, "accionVerde": verde, "accionAzul": azul})
    return c

def trama(c, cuerpo, t):
    with c.lock: return c.interpretarTrama(cuerpo, t)
RECTO = "S,0,0,0,1,0,0,0"

# Arranque: exige las tres acciones válidas
c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json")); c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
c.calibracionValida = True
c.actualizar({"activo": "1"}); assert not c.robotActivo
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL"}); assert not c.robotActivo
c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "VOLAR"}); assert not c.robotActivo
c.actualizar({"activo": "1", "accionRojo": "detener", "accionVerde": "DETENER", "accionAzul": "DETENER"}); assert c.robotActivo  # repetidas OK
assert c.accionesColor == {"ROJO": "DETENER", "VERDE": "DETENER", "AZUL": "DETENER"}
# Sin calibración no arranca aunque estén las acciones
c.actualizar({"activo": "0"}); c.actualizar({"activo": "1", "accionRojo": "DETENER", "accionVerde": "PERFIL", "accionAzul": "PERFIL"}); assert not c.robotActivo

# DETENER 5 s y reanudar
c = nuevo()
assert trama(c, RECTO, 0.0) == (180, 180)
trama(c, ROJO, 1.0)
assert trama(c, RECTO, 1.01) == (0, 0) and c.accionColor == "DETENER"
assert trama(c, RECTO, 5.9) == (0, 0)
trama(c, ROJO, 5.95)                                        # sigue sobre la marca: no se repite
assert trama(c, RECTO, 6.05) == (180, 180) and c.accionColor is None
trama(c, FONDO, 6.2); trama(c, ROJO, 6.3); assert c.accionColor is None   # parpadeo < COLOR_REARME: no repite
trama(c, FONDO, 6.4); trama(c, FONDO, 7.0); trama(c, ROJO, 7.1); assert c.accionColor == "DETENER"  # marca nueva
print("DETENER OK")

# PERFIL: alterna en cada marca y no toca la configuración guardada
c = nuevo()
trama(c, VERDE, 1.0); assert c.perfilActivoRapido() and not c.perfilRapido
assert trama(c, RECTO, 1.01) == (200, 200)
trama(c, FONDO, 1.1); trama(c, FONDO, 1.7); trama(c, VERDE, 1.8); assert not c.perfilActivoRapido()
trama(c, FONDO, 2.0); trama(c, FONDO, 2.6); trama(c, VERDE, 2.7); assert c.perfilActivoRapido()
c.actualizar({"activo": "0"}); assert not c.perfilActivoRapido() and not c.perfilRapido   # al parar vuelve al elegido
print("PERFIL OK")

# RETROCEDER 1,5 s, y la siguiente pasada por la misma marca se ignora
c = nuevo()
trama(c, AZUL, 1.0)
assert trama(c, RECTO, 1.01) == (-180, -180)
c.balanceMotores = 10; assert trama(c, RECTO, 2.0) == (-190, -170); c.balanceMotores = 0
trama(c, FONDO, 1.5); trama(c, FONDO, 2.2)
assert trama(c, RECTO, 2.51) == (180, 180)
trama(c, AZUL, 3.0); assert c.accionColor is None, "la marca que provocó el retroceso no debe repetirse"
trama(c, FONDO, 3.1); trama(c, FONDO, 3.7); trama(c, AZUL, 3.8); assert c.accionColor == "RETROCEDER"  # siguiente marca azul sí
print("RETROCEDER OK")

# Durante un giro de bifurcación no se dispara; si sigue sobre el color al terminar, sí
c = nuevo(); c.iniciarGiro(-1, 1.0)
trama(c, ROJO, 1.05); assert c.accionColor is None
c.faseGiro = None; trama(c, ROJO, 1.2); assert c.accionColor == "DETENER"
# PARAR cancela la acción en curso; con el robot parado los colores no hacen nada
c.actualizar({"activo": "0"}); assert c.accionColor is None
trama(c, AZUL, 9.0); assert c.accionColor is None
# Pérdida de enlace cancela
c = nuevo(); trama(c, ROJO, 1.0); c.ultimaTramaSensores = 1.0; c.vigilarEnlace(2.0); assert c.accionColor is None
# Sin las cinco referencias, los colores no disparan acciones
c = nuevo(); del c.coloresRef["LINEA"]
trama(c, ROJO, 1.0); assert c.accionColor is None and c.ultimaAccion == "NINGUNA"
import json; json.dumps(c.estado())
print("Todas las pruebas de color pasaron")

# --- Pausa de 5 s, rearme y reversa recta de 1,5 s ---
assert cb.ACCION_PAUSA == 5.0 and cb.ACCION_RETROCESO == 1.5

# Parpadeo del color durante la pausa (> COLOR_REARME): al terminar NO vuelve a disparar
c = nuevo()
trama(c, ROJO, 1.0); assert c.accionColor == "DETENER"
trama(c, FONDO, 2.0); trama(c, FONDO, 3.0); trama(c, ROJO, 3.1)          # el sensor se mueve en el borde
assert trama(c, RECTO, 6.05) == (180, 180) and c.accionColor is None     # terminó la pausa
trama(c, ROJO, 6.1); assert c.accionColor is None, "no debe repetir sobre la misma marca"
trama(c, FONDO, 6.2); trama(c, FONDO, 6.8); trama(c, ROJO, 6.9); assert c.accionColor == "DETENER"  # marca nueva
print("REARME EN PAUSA OK")

# Reversa recta a la velocidad base del perfil NORMAL, también desde el perfil rápido
c = nuevo(); c.Kp, c.Kd = 20.0, 12.0
c.perfilRapido = True; c.velocidadBase = 150; c.velocidadBaseRapida = 220
trama(c, AZUL, 1.0)
assert trama(c, RECTO, 1.01) == (-150, -150)
assert trama(c, "S,0,0,0,0,1,0,0", 1.02) == (-150, -150)   # sin PID: el error no la modifica
assert trama(c, "S,0,0,1,0,0,0,0", 1.03) == (-150, -150)
c.balanceMotores = 10; assert trama(c, RECTO, 1.04) == (-160, -140); c.balanceMotores = 0
assert trama(c, RECTO, 2.51) == (220, 220) and c.perfilActivoRapido()   # vuelve a la velocidad rápida
print("REVERSA RECTA OK")

# Reversa: trim propio (se suma al balance) y velocidad propia; por defecto idénticos a la reversa recta de antes
c = nuevo()
assert c.balanceReversa == 0 and c.velReversa == 0
assert c.estado()["balanceReversa"] == 0 and c.estado()["velReversa"] == 0
c.velocidadBase = 150
c.actualizar({"balanceReversa": "12"})
trama(c, AZUL, 1.0)
assert trama(c, RECTO, 1.01) == (-162, -138)          # izquierda retrocede más: la parte delantera gira a la izquierda
c.balanceMotores = 10
assert trama(c, RECTO, 1.02) == (-172, -128)          # se suma al balance normal
c.balanceMotores = 0; c.actualizar({"balanceReversa": "-12"})
assert trama(c, RECTO, 1.03) == (-138, -162)
c.actualizar({"balanceReversa": "0", "velReversa": "200"})
assert trama(c, RECTO, 1.04) == (-200, -200)           # velocidad propia, independiente de vBase
assert trama(c, RECTO, 2.51) == (150, 150)             # y al terminar vuelve a la velocidad de siempre
c.actualizar({"balanceReversa": "900", "velReversa": "999"})
assert (c.balanceReversa, c.velReversa) == (100, 255)
c.actualizar({"balanceReversa": "-900", "velReversa": "-5"})
assert (c.balanceReversa, c.velReversa) == (-100, 0)
c.actualizar({"balanceReversa": "7", "velReversa": "180"})
d = cb.Cerebro(c.archivoConfig)
assert (d.balanceReversa, d.velReversa) == (7, 180)    # persisten
error = c.actualizar({"velReversa": "", "balanceReversa": "3"})
assert error and "velReversa" in error and c.balanceReversa == 7   # vacío: se rechaza entero
# Los parámetros de reversa no afectan la marcha hacia delante
c = nuevo(); c.actualizar({"balanceReversa": "30", "velReversa": "255"})
assert trama(c, RECTO, 1.0) == (c.velocidadBase, c.velocidadBase)
print("REVERSA AJUSTABLE OK")
