# Primera actualización de robustez: parada por pérdida de línea, motivo de la última parada,
# guardado de parámetros fuera del lock, rechazo de valores no numéricos y telemetría del enlace.
# Simulación sin hardware: no necesita el ESP32 ni pyserial.
import sys, types, os, tempfile, json, time
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

RECTO = "S,0,0,0,1,0,0,0"      # El sensor central ve la línea
SIN_LINEA = "S,0,0,0,0,0,0,0"  # Ningún sensor digital ve la línea
FONDO = "C,1000,1000,1000,50"
ACCIONES = {"accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL"}

def nuevo(perdida=1000):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    c.velocidadBase, c.velocidadMax = 150, 200
    c.tiempoPerdidaLinea = perdida
    c.calibracionValida = True
    assert c.actualizar({"activo": "1", **ACCIONES}) is None and c.robotActivo
    return c

def trama(c, cuerpo, t):
    with c.lock: return c.interpretarTrama(cuerpo, t)

# --- Pérdida de línea: tras tiempoPerdidaLinea ms sin ver la línea el carrito se detiene ---
c = nuevo()
assert c.estado()["perdidaLinea"] == 1000 and c.estado()["motivoParada"] == "NINGUNO"
trama(c, RECTO, 0.9)
assert trama(c, SIN_LINEA, 1.0) is not None and c.robotActivo       # empieza a contar
assert trama(c, SIN_LINEA, 1.9) is not None and c.robotActivo       # 900 ms: aún no
motores = trama(c, SIN_LINEA, 2.01)
assert motores == (0, 0) and not c.robotActivo                      # >= 1000 ms: se detiene
assert "LÍNEA" in c.estado()["motivoParada"]
assert trama(c, RECTO, 2.1) == (0, 0)                               # y sigue detenido
# El siguiente ARRANCAR limpia el motivo y empieza con el contador a cero
c.calibracionValida = True
assert c.actualizar({"activo": "1", **ACCIONES}) is None and c.robotActivo
assert c.estado()["motivoParada"] == "NINGUNO"
assert trama(c, SIN_LINEA, 3.0) is not None and c.robotActivo       # contador nuevo, no el de la carrera anterior
print("PÉRDIDA DE LÍNEA: PARADA OK")

# Ver la línea en cualquier sensor digital reinicia la cuenta
c = nuevo()
trama(c, SIN_LINEA, 1.0); trama(c, SIN_LINEA, 1.8)
trama(c, "S,0,1,0,0,0,0,0", 1.9)                                    # solo el lateral izquierdo
trama(c, SIN_LINEA, 2.0); trama(c, SIN_LINEA, 2.8)
assert c.robotActivo                                                # 800 ms desde que volvió a perderla
trama(c, SIN_LINEA, 3.01); assert not c.robotActivo
print("PÉRDIDA DE LÍNEA: REINICIO OK")

# Los sensores exteriores (analógicos) no cuentan como línea
c = nuevo()
trama(c, "S,4000,0,0,0,0,0,4000", 1.0)
trama(c, "S,4000,0,0,0,0,0,4000", 2.01)
assert not c.robotActivo
print("PÉRDIDA DE LÍNEA: EXTERIORES NO CUENTAN OK")

# 0 = desactivada: nunca se detiene por esto
c = nuevo(perdida=0)
trama(c, SIN_LINEA, 1.0); trama(c, SIN_LINEA, 30.0)
assert c.robotActivo and c.motivoParada == "NINGUNO"
print("PÉRDIDA DE LÍNEA: DESACTIVADA OK")

# Durante la pausa por color, la reversa y el giro no se cuenta; al terminar empieza de cero
c = nuevo(); c.accionColor = "DETENER"; c.inicioAccion = 1.0
for t in (1.0, 3.0, 6.0, 10.9):
    assert trama(c, SIN_LINEA, t) == (0, 0) and c.robotActivo
assert trama(c, SIN_LINEA, 11.0) is not None and c.accionColor is None and c.robotActivo  # termina la pausa
assert trama(c, SIN_LINEA, 11.9) is not None and c.robotActivo                             # 900 ms desde el fin
trama(c, SIN_LINEA, 12.01); assert not c.robotActivo
c = nuevo(); c.accionColor = "RETROCEDER"; c.inicioAccion = 1.0
for t in (1.0, 2.0, 3.9):
    assert trama(c, SIN_LINEA, t) is not None and c.robotActivo
c = nuevo(); c.girosHabilitados = True
trama(c, "S,0,1,0,0,0,1,0", 1.0)
assert c.faseGiro is None                                           # GIROS_ACTIVOS apagado: no gira en la intersección
cb.GIROS_ACTIVOS = True
c = nuevo(); c.girosHabilitados = True
trama(c, "S,0,1,0,0,0,1,0", 1.0)                                    # intersección: arranca el giro
assert c.faseGiro is not None
trama(c, "S,0,0,0,0,0,0,0", 1.5)
trama(c, "S,0,0,0,0,0,0,0", 3.6)                                    # el giro termina por tiempo (GIRO_BUSQUEDA_MAX)
assert c.faseGiro is None and c.robotActivo                         # y no cuenta lo que duró
cb.GIROS_ACTIVOS = False
print("PÉRDIDA DE LÍNEA: NO CUENTA EN ACCIONES NI GIROS OK")

# Parámetro del dashboard: se guarda, se limita a 0-5000 y se ve en /estado
c = nuevo()
assert c.actualizar({"perdidaLinea": "2500"}) is None and c.tiempoPerdidaLinea == 2500
assert c.actualizar({"perdidaLinea": "99999"}) is None and c.tiempoPerdidaLinea == 5000
assert c.actualizar({"perdidaLinea": "-5"}) is None and c.tiempoPerdidaLinea == 0
c.actualizar({"perdidaLinea": "750"})
assert json.load(open(c.archivoConfig))["perdidaLinea"] == 750
assert cb.Cerebro(c.archivoConfig).tiempoPerdidaLinea == 750
assert cb.Cerebro(os.path.join(tempfile.mkdtemp(), "nuevo.json")).tiempoPerdidaLinea == 1000   # por defecto
print("PÉRDIDA DE LÍNEA: PARÁMETRO OK")

# --- Motivo de la última parada ---
c = nuevo(); c.actualizar({"activo": "0"})
assert "MANUAL" in c.estado()["motivoParada"]
c = nuevo(); c.vigilarEnlace(100.0)                                  # sin tramas S durante > TIMEOUT_ENLACE
assert not c.robotActivo and "ENLACE" in c.estado()["motivoParada"]
c = nuevo(); trama(c, "H,1,1,0,POWER_ON", 1.0)
assert not c.robotActivo and "REINICIO" in c.estado()["motivoParada"]
c = nuevo(); c.actualizar({"activo": "0"}); c.actualizar({"activo": "0"})
assert "MANUAL" in c.estado()["motivoParada"]
c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json")); c.actualizar({"activo": "0"})
assert c.motivoParada == "NINGUNO"                                   # parar lo que ya está parado no es una parada
print("MOTIVO DE PARADA OK")

# --- El archivo de configuración se escribe sin el lock del cerebro (el disco puede tardar) ---
c = nuevo()
vistos = []
escribir = c.escribirParametros
def espia(instantanea):
    vistos.append(c.lock.locked())
    return escribir(instantanea)
c.escribirParametros = espia
assert c.actualizar({"kp": "7"}) is None
assert vistos == [False] and json.load(open(c.archivoConfig))["kp"] == 7.0
c.actualizar({"activo": "0"})                                        # sin cambio de parámetros no se escribe
assert vistos == [False]
c.escribirParametros = escribir
# Dos guardados que se cruzan: el más viejo nunca pisa al más nuevo
with c.lock:
    c.Kp = 1.0; viejo = c.instantaneaParametros()
    c.Kp = 2.0; nuevoGuardado = c.instantaneaParametros()
c.escribirParametros(nuevoGuardado); c.escribirParametros(viejo)
assert json.load(open(c.archivoConfig))["kp"] == 2.0
c.guardarParametros()                                                # la forma simple sigue funcionando
assert json.load(open(c.archivoConfig))["kp"] == 2.0
print("GUARDADO FUERA DEL LOCK OK")

# --- Valores vacíos o no numéricos se rechazan enteros (antes se guardaban como 0) ---
c = nuevo(); c.actualizar({"activo": "0"})
antes = (c.Kp, c.Kd, c.velocidadBase)
error = c.actualizar({"kp": "", "kd": "9", "vBase": "120"})
assert error and "kp" in error
assert (c.Kp, c.Kd, c.velocidadBase) == antes                        # no cambió nada, ni lo válido
assert c.actualizar({"vBase": "abc"}) and c.velocidadBase == antes[2]
assert c.actualizar({"perdidaLinea": ""}) and c.tiempoPerdidaLinea == 1000
assert c.actualizar({"giros": ""}) and c.girosHabilitados   # vacío: se rechaza y sigue activada por defecto
assert c.actualizar({"kp": "-1.5", "vBase": "120", "perdidaLinea": "800"}) is None
assert c.Kp == -1.5 and c.velocidadBase == 120 and c.tiempoPerdidaLinea == 800
assert c.actualizar({"kp": "2.5abc"}) is None and c.Kp == 2.5        # como Arduino: lee el número del principio
print("VALIDACIÓN OK")

# --- Telemetría del enlace: intervalos entre tramas S y latencia de la Pi ---
c = nuevo(); c.ultimaTramaSensores = None                            # la primera trama no tiene intervalo
e = c.estado()["enlaceStats"]
assert e["tramasS"] == 0 and e["tardias"] == 0 and e["muyTardias"] == 0 and e["latenciaMaxMs"] == 0
for t in (1.000, 1.010, 1.021, 1.030):                               # ritmo normal
    trama(c, RECTO, t)
e = c.estado()["enlaceStats"]
assert e["tramasS"] == 4 and e["tardias"] == 0 and 10.9 < e["intervaloMaxMs"] < 11.1
trama(c, RECTO, 1.060)                                               # 30 ms: tarde
trama(c, RECTO, 1.070)
trama(c, RECTO, 1.150)                                               # 80 ms: muy tarde
e = c.estado()["enlaceStats"]
assert e["tramasS"] == 7 and e["tardias"] == 2 and e["muyTardias"] == 1 and 79.9 < e["intervaloMaxMs"] < 80.1
# Latencia: desde que se leyó la trama hasta que la orden M está lista
c = nuevo(); c.ultimaTramaSensores = None
c.tomarSalida((0, 0), time.monotonic() - 0.020)
e = c.estado()["enlaceStats"]
assert 19 < e["latenciaMaxMs"] < 200 and e["latenciaMediaMs"] > 0
c.tomarSalida(None, time.monotonic() - 5.0)                          # sin orden M no es una respuesta a una trama S
assert c.estado()["enlaceStats"]["latenciaMaxMs"] < 200
# Se reinicia al ARRANCAR y se conserva al PARAR
c = nuevo(); trama(c, RECTO, 1.0); trama(c, RECTO, 1.2)
c.actualizar({"activo": "0"}); assert c.estado()["enlaceStats"]["tramasS"] == 2
c.calibracionValida = True; c.actualizar({"activo": "1", **ACCIONES})
assert c.estado()["enlaceStats"] == nuevo().estado()["enlaceStats"]
print("TELEMETRÍA OK")

json.dumps(c.estado())
print("Todas las pruebas de seguridad pasaron")
