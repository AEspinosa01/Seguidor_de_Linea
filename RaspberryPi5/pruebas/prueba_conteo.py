# Conteo de segmentos de color y rechazo de cambios color-acción con el carrito en marcha.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

ROJO, VERDE, AZUL, FONDO = "C,3000,500,500,4000", "C,500,3000,500,4000", "C,500,800,3000,4000", "C,1000,1000,1000,50"
RECTO = "S,0,0,0,1,0,0,0"

def nuevo(rojo="PERFIL", verde="PERFIL", azul="PERFIL"):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    c.velocidadBase, c.velocidadMax, c.velocidadBaseRapida, c.velocidadMaxRapida = 180, 220, 200, 255
    c.coloresRef = {"ROJO": [3000, 500, 500, 4000], "VERDE": [500, 3000, 500, 4000], "AZUL": [500, 800, 3000, 4000],
                    "FONDO": [1000, 1000, 1000, 50], "LINEA": [10, 10, 10, 5]}
    c.confirmColor = 1
    c.calibracionValida = True
    assert c.actualizar({"activo": "1", "accionRojo": rojo, "accionVerde": verde, "accionAzul": azul}) is None
    return c

def trama(c, cuerpo, t):
    with c.lock: return c.interpretarTrama(cuerpo, t)

def pasar(c, color, t):
    """Cruza una marca nueva: fondo, hueco largo (rearme) y el color."""
    trama(c, FONDO, t); trama(c, FONDO, t + 0.7); trama(c, color, t + 0.8)

# Empieza en cero y es parte del estado que ve el dashboard
c = nuevo()
assert c.estado()["conteoColores"] == {"ROJO": 0, "VERDE": 0, "AZUL": 0}

# Una marca = una cuenta, aunque el color se lea varias veces seguidas o parpadee en el borde
trama(c, ROJO, 1.0); trama(c, ROJO, 1.1); trama(c, ROJO, 1.2)
assert c.conteoColores == {"ROJO": 1, "VERDE": 0, "AZUL": 0}
trama(c, FONDO, 1.3); trama(c, ROJO, 1.4)                       # parpadeo < COLOR_REARME
assert c.conteoColores["ROJO"] == 1
pasar(c, ROJO, 2.0); assert c.conteoColores["ROJO"] == 2         # marca nueva
pasar(c, VERDE, 3.0); pasar(c, VERDE, 4.0); pasar(c, AZUL, 5.0)
assert c.estado()["conteoColores"] == {"ROJO": 2, "VERDE": 2, "AZUL": 1}

# Parado encima de una marca (DETENER) no suma, ni siquiera con la lectura parpadeando durante los 10 s
c = nuevo(rojo="DETENER")
trama(c, ROJO, 1.0); assert c.accionColor == "DETENER" and c.conteoColores["ROJO"] == 1
trama(c, FONDO, 2.0); trama(c, FONDO, 3.0); trama(c, ROJO, 3.1)
trama(c, RECTO, 11.05); trama(c, ROJO, 11.1)
assert c.conteoColores["ROJO"] == 1

# Tras RETROCEDER el sensor sale de la marca y vuelve a entrar (sin repetir la acción)
# a) Pasados 0,5 s fuera de la marca, la reentrada se cuenta como encontrada otra vez
c = nuevo(azul="RETROCEDER")
trama(c, AZUL, 1.0); assert c.conteoColores["AZUL"] == 1
trama(c, FONDO, 1.5); trama(c, FONDO, 2.5); trama(c, RECTO, 4.01)
trama(c, FONDO, 4.1); trama(c, FONDO, 4.6); trama(c, AZUL, 4.7)
assert c.accionColor is None and c.conteoColores["AZUL"] == 2
# b) Si vuelve a verla antes de que pasen 0,5 s desde que terminó el retroceso, es la misma pasada: no suma
c = nuevo(azul="RETROCEDER")
trama(c, AZUL, 1.0)
trama(c, FONDO, 1.5); trama(c, FONDO, 2.5); trama(c, RECTO, 4.01)
trama(c, AZUL, 4.3); assert c.accionColor is None and c.conteoColores["AZUL"] == 1

# Sin las cinco referencias, o con la lectura de colores desactivada, no cuenta
c = nuevo(); del c.coloresRef["LINEA"]; trama(c, ROJO, 1.0); assert c.conteoColores["ROJO"] == 0
c = nuevo(); c.coloresHabilitados = False; trama(c, ROJO, 1.0); assert c.conteoColores["ROJO"] == 0

# PARAR conserva el conteo; el siguiente ARRANCAR lo pone a cero
c = nuevo(); trama(c, ROJO, 1.0); pasar(c, AZUL, 2.0)
c.actualizar({"activo": "0"})
assert c.conteoColores == {"ROJO": 1, "VERDE": 0, "AZUL": 1} and c.estado()["conteoColores"]["ROJO"] == 1
c.calibracionValida = True
c.actualizar({"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL"})
assert c.robotActivo and c.conteoColores == {"ROJO": 0, "VERDE": 0, "AZUL": 0}
print("CONTEO OK")

# Cambiar la relación color-acción con el carrito en marcha: se rechaza con un mensaje y no cambia nada
c = nuevo(rojo="DETENER", verde="PERFIL", azul="RETROCEDER")
error = c.actualizar({"accionRojo": "PERFIL"})
assert error and "movimiento" in error
assert c.accionesColor == {"ROJO": "DETENER", "VERDE": "PERFIL", "AZUL": "RETROCEDER"}
assert c.actualizar({"accionVerde": "VOLAR"})                                    # también rechaza basura
assert c.actualizar({"accionAzul": ""})                                         # y quitar una acción
assert c.accionesColor == {"ROJO": "DETENER", "VERDE": "PERFIL", "AZUL": "RETROCEDER"}
assert c.actualizar({"accionRojo": "detener", "accionVerde": "PERFIL"}) is None  # la misma asignación no es un cambio
assert c.actualizar({"kp": "5"}) is None and c.Kp == 5.0                         # otros ajustes siguen igual
assert c.actualizar({"activo": "1", "accionRojo": "PERFIL"})                     # ni arrancando de nuevo con otra asignación
assert c.accionesColor["ROJO"] == "DETENER" and c.robotActivo
# Detenido sí se puede, porque se asigna al INICIAR/ARRANCAR
c.actualizar({"activo": "0"})
assert c.actualizar({"accionRojo": "PERFIL"}) is None
print("ERROR AL CAMBIAR EN MARCHA OK")

json.dumps(c.estado())
print("Todas las pruebas de conteo pasaron")
