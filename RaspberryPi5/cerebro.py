#!/usr/bin/env python3
# =====================================================================
# CEREBRO DEL SEGUIDOR DE LÍNEA: PID + BIFURCACIONES + DASHBOARD + TRIM
# Placa: Raspberry Pi 5 | Esclavo de sensores y actuadores: ESP32-S3
# Toda la toma de decisiones vive aquí; el ESP32 solo lee sensores y
# aplica las órdenes. Documentación: FUNCIONAMIENTO.md
# =====================================================================

import argparse
import json
import math
import os
import re
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import serial

import wifi

DIRECTORIO = os.path.dirname(os.path.abspath(__file__))

# --- ENLACE CON EL ESP32-S3 ---
PUERTO_SERIE   = "/dev/ttyAMA0"  # UART0 de la Pi 5 (GPIO 14/15) con dtparam=uart0=on
BAUDIOS_ENLACE = 460800
TIMEOUT_ENLACE = 0.5             # s sin tramas de sensores -> enlace perdido y robot detenido

# --- SERVIDOR WEB Y PERSISTENCIA ---
PUERTO_HTTP    = 80
ARCHIVO_CONFIG = os.path.join(DIRECTORIO, "config.json")
ARCHIVO_HTML   = os.path.join(DIRECTORIO, "dashboard.html")

# --- TIEMPOS DE LA MANIOBRA DE GIRO (s) ---
GIRO_PARADA       = 0.100  # Detenerse
GIRO_AVANCE       = 0.150  # Avanzar recto para centrar el eje sobre el cruce
GIRO_CIEGO        = 0.250  # Girar a ciegas para salir de la línea actual
GIRO_BUSQUEDA_MAX = 2.0    # Seguir girando hasta que el centro vea línea
# Mientras se desarrolla la detección de bifurcaciones en Y, el carrito NO gira en las intersecciones:
# la maniobra de giro (iniciarGiro / avanzarGiro) sigue en el código pero no se dispara
GIROS_ACTIVOS = False

# --- DETECCIÓN DE BIFURCACIONES EN Y ---
# Una Y se ve en el array digital como una sola línea (el tronco: el sensor central sobre la línea y
# como mucho 3 sensores activos) que se parte en DOS líneas separadas por un hueco: el sensor central
# sin línea con línea a su izquierda Y a su derecha (p. ej. 1 1 0 1 1, 0 1 0 1 0 o 1 0 0 0 1).
# Ni una recta, ni una curva, ni un cruce o una T (todos los sensores a la vez) producen ese hueco.
BIF_TRONCO_VENTANA = 0.5    # s: el hueco solo vale si se vio el tronco en este tiempo antes
BIF_CONFIRMACION   = 0.030  # s que debe durar seguido un hueco FUERTE (centro sin línea y línea en los DOS laterales)
# Un hueco débil (solo los sensores centrales vecinos) puede ser el sensor central parpadeando por las
# vibraciones sobre una línea gruesa, así que debe durar más: es el parámetro bifConfirm (ms) del dashboard
BIF_REARME         = 1.0    # s sin hueco para poder contar otra bifurcación (cuenta cada Y una vez)

# --- CÓMO TOMA EL CARRITO UNA BIFURCACIÓN EN Y ---
# Antes de cada Y hay una marca negra en el suelo, a la izquierda o a la derecha, que ven los sensores
# exteriores (leen por ENCIMA del umbral). Al verla, el carrito baja a la velocidad mínima (vMinima) sin
# dejar de seguir la línea, hasta que el detector encuentra la Y. Entonces toma la rama del lado de la
# marca (o la de la izquierda si no hubo marca) sin detenerse: ignora los sensores del otro lado, así
# el PID lo mete en la rama elegida, y cuando la otra rama sale de su vista recupera la velocidad normal.
BIF_MARCA_CONFIRMACION = 0.020  # s que la marca debe verse seguida (filtra el ruido de un sensor)
# Tras tomar una rama, las dos ramas (paralelas) vuelven a unirse más adelante. Al unirse, la OTRA rama
# entra en el campo del sensor exterior del lado contrario y parece una marca nueva, con lo que el carrito
# bajaría a la velocidad mínima de todo el recorrido y tomaría la rama equivocada en la siguiente Y.
# Por eso, tras cada rama se ignoran las marcas del lado contrario hasta que ese sensor ve la unión y la
# supera (sube por encima del umbral y vuelve a bajar), o pasa BIF_UNION_MAX.
BIF_UNION_MIN          = 0.5    # s tras la rama antes de dar por vista la unión (la cola de la separación no cuenta)
BIF_UNION_MAX          = 10.0   # s máximos esperando la unión: si no la vio, vuelve a atender las marcas de ese lado
BIF_RAMA_SALIDA        = 0.15   # s sin ver la otra rama para dar por tomada la rama elegida
BIF_RAMA_MAX           = 1.5    # s máximos tomando la rama (por seguridad)
BIF_EVENTOS_MAX        = 12     # Últimos eventos de bifurcación que guarda el dashboard (marcas, Y, ramas)
BIF_DIRECCION_DEFECTO  = -1     # Sin marca: la rama de la izquierda (-1 izquierda, +1 derecha)

# Si de pronto ningún sensor digital ve la línea (p. ej. al cruzar una marca de color) y el carrito
# venía casi centrado (|error| <= RECTO_ERROR_MAX), sigue RECTO sin corregir durante rectoPerdida ms
# a ver si la recupera. Sin esto, el último error se mantiene y el carrito vira de golpe.
RECTO_ERROR_MAX    = 2

# --- CALIBRACIÓN DE LOS SENSORES EXTERIORES ---
# El carrito gira UNA VUELTA COMPLETA (360°) sobre sí mismo hacia la izquierda, así los dos sensores
# exteriores cruzan la línea sí o sí. Sin giroscopio, la vuelta se detecta con el sensor central:
# el carrito empieza sobre la línea y cada vez que la vuelve a ver (tras perderla) cuenta una pasada.
# Con línea delante y detrás hay 2 pasadas por vuelta (a los 180° y a los 360°); si la línea solo
# sigue hacia delante (inicio de pista) hay 1 (parámetro calibPasadas). Así no depende de cuánto patine.
# Los CALIB_* siguientes son los valores por defecto de los parámetros del dashboard
# (calibVelocidad, calibKick, calibGiroMax, calibPasadas, calibVueltas). Da calibVueltas vueltas (3 por defecto)
# a calibVelocidad, con un golpe de arranque inicial de calibKick ms a la velocidad máxima del perfil rápido
# (el motor derecho no arranca con un PWM bajo, pero una vez girando sí lo mantiene), y se detiene cuando el sensor central completa calibVueltas × calibPasadas pasadas.
CALIB_VELOCIDAD     = 170   # PWM del giro, tras el golpe de arranque (100-255)
CALIB_KICK_MS       = 150   # ms de golpe de arranque a la velocidad máxima del perfil rápido (0 = sin golpe)
CALIB_GIRO_MAX      = 12000 # ms máximos para completar todas las vueltas; si no, la calibración falla
CALIB_PASADAS       = 2     # Pasadas por la línea que dan una vuelta completa (2 = línea delante y detrás)
CALIB_VUELTAS       = 3     # Vueltas completas que da el carrito al calibrar
CALIB_REBOTE        = 0.030 # s sin ver la línea para que volver a verla cuente como una pasada nueva
CALIB_CONTRASTE_MIN = 600   # Diferencia mínima entre máximo y mínimo de cada sensor (cuentas del ADC)

# --- ACCIONES POR COLOR (sensor TCS34725) ---
# Con el carrito en marcha, al detectar ROJO, VERDE o AZUL se ejecuta la acción
# que se le asignó a ese color en el dashboard antes de ARRANCAR
ACCIONES_COLOR = {
    "PERFIL": "Cambiar perfil normal/rápido",
    "DETENER": "Detenerse 5 s",
    "RETROCEDER": "Retroceder 1,5 s",
}
COLORES_ACCION = {"ROJO": "accionRojo", "VERDE": "accionVerde", "AZUL": "accionAzul"}  # Color -> parámetro de /actualizar
ACCION_PAUSA     = 5.0   # s detenido (proporcional a la reversa de 1,5 s)
ACCION_RETROCESO = 1.5   # s marcha atrás
COLOR_REARME     = 0.5  # s sin ver un color para que pueda volver a disparar su acción

# --- CLASIFICACIÓN DE COLOR POR REFERENCIAS ---
# Con las cinco referencias guardadas desde el dashboard, cada lectura se
# clasifica como la referencia más parecida (tono y brillo). Si falta alguna,
# se usa identificarColor() con sus umbrales fijos.
COLORES_REFERENCIA = {  # Clave -> resultado que muestra el dashboard
    "FONDO": "BLANCO / OTRO",
    "LINEA": "OSCURO / NEGRO",
    "ROJO": "ROJO",
    "VERDE": "VERDE",
    "AZUL": "AZUL",
}
PESO_TONO           = 10.0  # Peso del tono (R, G, B normalizados) frente al brillo en la distancia
MUESTRAS_REFERENCIA = 5     # Lecturas (100 ms cada una) que se promedian al guardar una referencia
# Sube cuando cambia algo del sensor que invalida las referencias guardadas en config.json
# (1 = ganancia 4x, 2 = ganancia 16x). Las de otra versión se descartan al arrancar.
VERSION_REFERENCIAS = 2
# Un color de acción solo se acepta si cada canal (R, G, B y CLEAR) queda dentro de
# ±margenColor % de su referencia. Los canales de menos de este número de cuentas
# se comparan como si valieran esto, para que el ruido de pocas cuentas no cuente como desvío.
CUENTAS_MIN_DESVIO = 20
FUERA_DE_MARGEN = "OTRO (FUERA DE MARGEN)"

# Valores por defecto (primer arranque o config.json borrado); los mismos que tenía la NVS
PARAMETROS_POR_DEFECTO = {
    "kp": 20.0,
    "ki": 0.0,
    "kd": 12.0,
    "vBase": 110,
    "vMax": 160,
    "vBaseRapida": 200,
    "vMaxRapida": 255,
    "rapido": False,
    "balance": 0,
    "fPwm": 500,
    "giros": True,
    "umbral": 2000,
    "bNeo": 255,
    "bTCS": 255,
    "coloresRef": {},  # Se guardan desde el dashboard; sin ellas los colores no disparan acciones
    "margenColor": 20,   # % de desvío máximo de cada canal respecto a la referencia del color
    "confirmColor": 2,   # Lecturas seguidas del mismo color para disparar su acción
    "intervaloColor": 100,  # ms entre lecturas del sensor de color (menos = detecta antes)
    "frenoCurva": 0,        # Perfil rápido: PWM que se resta a la base por cada unidad de |error|
    "perdidaLinea": 1000,   # ms sin ver la línea (ningún sensor digital) tras los que el carrito se detiene; 0 = off
    "rectoPerdida": 300,    # ms que sigue recto sin corregir al perder la línea yendo centrado; 0 = off
    "vMinima": 90,          # PWM al acercarse a una bifurcación en Y tras ver la marca (30-255)
    "bifConfirm": 120,      # ms que debe durar un hueco débil para contar una Y (30-500); más = menos falsos
    "bifAprox": 3000,       # ms máximos yendo a velocidad mínima tras una marca sin encontrar la Y (500-15000)
    "balanceReversa": 0,    # Compensación L/R extra solo al retroceder, se suma al balance (-100 a 100)
    "velReversa": 0,        # PWM al retroceder (0 = la velocidad base del perfil normal; 1-255)
    "calibVelocidad": CALIB_VELOCIDAD,       # PWM del giro de calibración (100-255)
    "calibKick": CALIB_KICK_MS,              # ms de golpe de arranque (velocidad máxima del perfil rápido) al empezar a girar; 0 = off
    "calibGiroMax": CALIB_GIRO_MAX,          # ms máximos para completar todas las vueltas (2000-30000)
    "calibPasadas": CALIB_PASADAS,           # pasadas por la línea por vuelta: 2 (delante y detrás) o 1 (solo delante)
    "calibVueltas": CALIB_VUELTAS,           # vueltas completas del giro de calibración (1-5)
    "colores": True,     # Lectura de colores activada: los colores disparan sus acciones
    # Wi-Fi (solo se editan en config.json; ver FUNCIONAMIENTO.md, sección 14)
    "wifiHotspotSsid": "Seguidor-Config",  # Red que crea la Pi si no encuentra ninguna conocida
    "wifiHotspotClave": "seguidor2026",    # Contraseña WPA2 del hotspot (8-63 caracteres): cámbiala
    "wifiEsperaInicial": 45,               # s esperando una red conocida al arrancar antes del hotspot
    "wifiReintento": 120,                  # s entre reintentos de las redes conocidas con el hotspot arriba
}


# Parámetros de /actualizar que deben traer un número: un valor vacío o con letras se rechaza
# entero en lugar de guardarse como 0 (un campo vacío del dashboard dejaría kp = 0 o vBase = 0)
CLAVES_ENTERAS = ("umbral", "vBase", "vMax", "vBaseRapida", "vMaxRapida", "balance", "fPwm", "bNeo", "bTCS",
                  "margenColor", "confirmColor", "intervaloColor", "frenoCurva", "perdidaLinea", "rectoPerdida", "vMinima", "bifConfirm", "bifAprox", "balanceReversa", "velReversa",
                  "calibVelocidad", "calibKick", "calibGiroMax", "calibPasadas", "calibVueltas",
                  "activo", "calibrar", "giros", "rapido", "colores", "borrarColores", "borrarBifurcaciones")
CLAVES_REALES = ("kp", "ki", "kd")

# --- TELEMETRÍA DEL ENLACE (intervalo entre tramas S; el ESP32 las manda cada 10 ms) ---
TRAMA_TARDIA     = 0.015  # s entre dos tramas S a partir de los cuales se cuenta como "tarde"
TRAMA_MUY_TARDIA = 0.050  # s a partir de los cuales se cuenta además como "muy tarde"


def constrain(valor, minimo, maximo):
    return max(minimo, min(maximo, valor))


# Equivalentes a String::toInt() / toFloat() de Arduino: leen el número del
# principio del texto y devuelven 0 si no hay ninguno
_ENTERO = re.compile(r"\s*[-+]?\d+")
_REAL = re.compile(r"\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?")


def aEntero(texto):
    m = _ENTERO.match(texto)
    return int(m.group()) if m else 0


def aReal(texto):
    m = _REAL.match(texto)
    valor = float(m.group()) if m else 0.0
    return valor if math.isfinite(valor) else 0.0


# =====================================================================
# PROTOCOLO CON EL ESP32
# Cada trama es una línea "<cuerpo>*<XX>\n", con XX = XOR de los bytes
# del cuerpo en hexadecimal (como NMEA).
# =====================================================================

def checksum(cuerpo):
    suma = 0
    for byte in cuerpo:
        suma ^= byte
    return suma


def armarTrama(cuerpo):
    datos = cuerpo.encode()
    return datos + b"*%02X\n" % checksum(datos)


def verificarTrama(linea):
    """Devuelve el cuerpo de la trama como texto, o None si el checksum no cuadra."""
    pos = linea.rfind(b"*")
    if pos < 0 or len(linea) - pos != 3:
        return None
    try:
        recibida = int(linea[pos + 1:], 16)
    except ValueError:
        return None
    cuerpo = linea[:pos]
    if checksum(cuerpo) != recibida:
        return None
    return cuerpo.decode("utf-8", "replace")


# =====================================================================
# CEREBRO: ESTADO, CONTROL Y PARÁMETROS
# Todos los métodos que tocan el estado se llaman con self.lock tomado.
# =====================================================================

class Cerebro:
    def __init__(self, archivoConfig):
        self.lock = threading.Lock()
        self.archivoConfig = archivoConfig
        self.inicio = time.monotonic()

        # --- VARIABLES DE CONTROL E ILUMINACIÓN ---
        self.robotActivo = False
        self.velocidadBase = 170         # Perfil normal
        self.velocidadMax = 200
        self.velocidadBaseRapida = 200   # Perfil rápido
        self.velocidadMaxRapida = 255
        self.perfilRapido = False
        self.balanceMotores = 0  # Compensación L/R (-100 a 100)

        self.Kp = 0.0
        self.Ki = 0.0
        self.Kd = 0.0

        self.frecuenciaPWM = 16000
        self.brilloNeoPixel = 255
        self.brilloLED_TCS = 1

        # --- VARIABLES DE GIRO Y MEMORIA ---
        self.girosHabilitados = True     # Detección de bifurcaciones en Y activada (botón del dashboard)
        self.umbralGiro = 2000
        self.direccionProximoGiro = -1
        self.velocidadMinima = 90        # PWM al acercarse a una bifurcación en Y (dashboard)
        self.bifConfirmMs = 120          # ms que debe durar un hueco débil para contar una Y (dashboard)
        self.bifAproxMs = 3000           # ms máximos de aproximación lenta tras una marca sin hallar la Y (dashboard)
        self.balanceReversa = 0          # Compensación L/R solo en reversa, extra al balance (dashboard)
        self.velReversa = 0              # PWM en reversa (0 = velocidad base del perfil normal) (dashboard)
        self.ignorarMarcaLado = None     # Tras una rama, lado de las marcas que se ignoran hasta pasar la unión
        self.ignorarDesde = 0.0
        self.ignorarVista = False        # El sensor de ese lado ya vio la unión (falta que la supere)
        self.bifEventos = []             # Últimos eventos de bifurcación (texto) para diagnosticar en pista
        self.bifT0 = None                # Instante del primer evento de la carrera: los tiempos salen relativos
        self.marcaLado = None            # Lado de la marca que se está viendo (-1 izq, +1 der) y desde cuándo
        self.marcaDesde = None
        self.aproximando = False         # Vio la marca y baja la velocidad hasta encontrar la Y
        self.inicioAproximacion = 0.0
        self.ramaDireccion = None        # Rama que está tomando (-1 izq, +1 der); None = ninguna
        self.ramaPorMarca = False        # La rama elegida venía de una marca (False = por defecto)
        self.inicioRama = 0.0
        self.ramaSinHuecoDesde = None

        # --- CALIBRACIÓN DE LOS SENSORES EXTERIORES ---
        self.calibrando = False
        self.calibracionValida = False  # Una calibración correcta habilita un único INICIAR
        self.inicioCalibracion = 0.0
        self.calibMin = [4095, 4095]    # [izquierdo, derecho]
        self.calibMax = [0, 0]
        # Parámetros del giro (dashboard)
        self.calibVelocidad = CALIB_VELOCIDAD
        self.calibKickMs = CALIB_KICK_MS
        self.calibGiroMaxMs = CALIB_GIRO_MAX
        self.calibPasadas = CALIB_PASADAS
        self.calibVueltas = CALIB_VUELTAS
        self.calibViendo = None        # ¿El sensor central ve la línea? None = aún sin la primera trama
        self.calibBajoDesde = None     # Desde cuándo no la ve
        self.calibContadas = 0         # Pasadas por la línea desde que empezó a girar
        self.detalleCalibracion = ""
        self.umbralIzq = None           # None = sin calibrar: se usa umbralGiro
        self.umbralDer = None
        self.resultadoCalibracion = "PENDIENTE"

        # --- ACCIONES POR COLOR ---
        self.accionesColor = {"ROJO": None, "VERDE": None, "AZUL": None}  # Se eligen en cada ARRANCAR
        self.accionColor = None              # Acción en curso: None, "DETENER" o "RETROCEDER"
        self.inicioAccion = 0.0
        self.perfilCambiadoPorColor = False  # La acción PERFIL invierte el perfil solo durante la carrera
        self.colorBloqueado = None           # Color que ya disparó su acción y aún no se rearmó
        self.ultimaVezColorBloqueado = 0.0
        self.colorIgnorarUnaVez = None       # Tras RETROCEDER, el carrito vuelve a pasar por la misma marca
        self.ultimaAccion = "NINGUNA"
        # Segmentos de color encontrados en la carrera. Se ponen a cero en cada ARRANCAR y se
        # conservan al PARAR para poder leerlos después
        self.conteoColores = {color: 0 for color in COLORES_ACCION}
        # Bifurcaciones en Y detectadas. Se cuentan también con el carrito parado (arrastrado a mano
        # sobre la pista), se ponen a cero en cada ARRANCAR y se conservan al PARAR
        self.conteoBifurcaciones = 0
        self.bifUltimoPatron = "-"      # Lectura de los 5 sensores digitales en el momento de contarla
        self.bifTroncoVisto = None      # Instante del último fotograma con tronco (línea única bajo el eje)
        self.bifHuecoDesde = None       # Desde cuándo dura el hueco (solo si venía de un tronco)
        self.bifContada = False         # La Y actual ya se contó: hasta que el hueco desaparezca no cuenta otra
        self.bifSinHuecoDesde = None
        self.bifHuecoVisto = False

        self.error = 0
        self.ultimoError = 0
        self.integral = 0.0
        self.derivativa = 0.0
        self.correccionPID = 0.0

        self.lecturasIR = [0, 0, 0, 0, 0, 0, 0]

        # --- SENSOR DE COLOR (lecturas crudas que manda el ESP32) ---
        self.rgbR = self.rgbG = self.rgbB = self.rgbC = 0
        self.colorDetectado = "NINGUNO"
        self.coloresRef = {}  # Clave de COLORES_REFERENCIA -> [r, g, b, c] guardados desde el dashboard
        self.ultimasLecturasRGB = deque(maxlen=MUESTRAS_REFERENCIA)
        self.margenColor = 20
        self.confirmColor = 2
        self.intervaloColor = 100
        self.frenoCurva = 0
        self.tiempoPerdidaLinea = 1000  # ms sin línea para detenerse (0 = desactivado)
        self.inicioPerdidaLinea = None  # Instante desde el que ningún sensor digital ve la línea
        self.tiempoRectoPerdida = 300   # ms siguiendo recto sin corregir tras perder la línea yendo centrado (0 = off)
        self.inicioRecto = None         # Instante en que se perdió la línea y empezó a ir recto
        self.rectoPermitido = False     # Venía centrado cuando se perdió: puede ir recto
        self.rectosSinLinea = 0         # Veces que siguió recto al perder la línea (se pone a cero al ARRANCAR)
        self.motivoParada = "NINGUNO"   # Por qué se detuvo el carrito la última vez (se limpia al ARRANCAR)
        self.coloresHabilitados = True  # Desactivada: el sensor se sigue leyendo pero no dispara acciones
        self.colorMasParecido = None  # Diagnóstico: color de acción más cercano a la última lectura
        self.desvioColor = None       # y su desvío máximo en % (el canal que más se aleja)
        self.colorCandidato = None    # Confirmación: color de la última lectura y cuántas seguidas lleva
        self.lecturasCandidato = 0

        # --- MANIOBRA DE GIRO (máquina de estados no bloqueante) ---
        self.faseGiro = None  # None, "PARADA", "AVANCE", "CIEGO" o "BUSQUEDA"
        self.inicioFase = 0.0
        self.direccionGiro = -1

        # --- ESTADO DEL ESP32 Y DEL ENLACE ---
        self.esp32Detectado = False
        self.ultimaTramaSensores = None
        self.causaReinicioStr = ""
        self.uptimeESP = 0
        self.tcsConectado = False
        self.erroresESP = 0       # Tramas malas que recibió el ESP32
        self.tramasErroneas = 0   # Tramas malas que recibió la Pi
        self.comandosPendientes = []
        self.reiniciarEstadisticasEnlace()

        # Guardado de config.json: se escribe fuera de self.lock (el disco puede tardar), así que
        # tiene su propio lock y un número de versión para que un guardado viejo no pise a uno nuevo
        self.lockArchivo = threading.Lock()
        self.versionParametros = 0
        self.ultimaVersionEscrita = 0

        # --- WI-FI ---
        self.wifi = None  # GestorWifi (lo crea main(); None en las pruebas o con --sin-wifi)

        # Los valores de arriba no son los reales: cargarParametros() los reemplaza
        self.cargarParametros()

    # -----------------------------------------------------------------
    # Persistencia (sustituye a la NVS del firmware original)
    # -----------------------------------------------------------------

    def cargarParametros(self):
        datos = {}
        try:
            with open(self.archivoConfig, encoding="utf-8") as f:
                datos = json.load(f)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            print(f"! {self.archivoConfig} ilegible ({e}); se usan los valores por defecto.")
        if not isinstance(datos, dict):
            datos = {}

        def leer(clave, tipo):
            try:
                return tipo(datos[clave])
            except (KeyError, TypeError, ValueError):
                return PARAMETROS_POR_DEFECTO[clave]

        self.Kp = leer("kp", float)
        self.Ki = leer("ki", float)
        self.Kd = leer("kd", float)
        self.velocidadBase = leer("vBase", int)
        self.velocidadMax = leer("vMax", int)
        self.velocidadBaseRapida = leer("vBaseRapida", int)
        self.velocidadMaxRapida = leer("vMaxRapida", int)
        self.perfilRapido = leer("rapido", bool)
        self.balanceMotores = leer("balance", int)
        self.frecuenciaPWM = leer("fPwm", int)
        self.girosHabilitados = leer("giros", bool)
        self.umbralGiro = leer("umbral", int)
        self.brilloNeoPixel = leer("bNeo", int)
        self.brilloLED_TCS = leer("bTCS", int)
        self.margenColor = leer("margenColor", int)
        self.confirmColor = leer("confirmColor", int)
        self.intervaloColor = constrain(leer("intervaloColor", int), 20, 500)
        self.frenoCurva = constrain(leer("frenoCurva", int), 0, 100)
        self.tiempoPerdidaLinea = constrain(leer("perdidaLinea", int), 0, 5000)
        self.tiempoRectoPerdida = constrain(leer("rectoPerdida", int), 0, 2000)
        self.velocidadMinima = constrain(leer("vMinima", int), 30, 255)
        self.bifConfirmMs = constrain(leer("bifConfirm", int), 30, 500)
        self.bifAproxMs = constrain(leer("bifAprox", int), 500, 15000)
        self.balanceReversa = constrain(leer("balanceReversa", int), -100, 100)
        self.velReversa = constrain(leer("velReversa", int), 0, 255)
        self.calibVelocidad = constrain(leer("calibVelocidad", int), 100, 255)
        self.calibKickMs = constrain(leer("calibKick", int), 0, 300)
        self.calibGiroMaxMs = constrain(leer("calibGiroMax", int), 2000, 30000)
        self.calibPasadas = constrain(leer("calibPasadas", int), 1, 2)
        self.calibVueltas = constrain(leer("calibVueltas", int), 1, 5)
        self.coloresHabilitados = leer("colores", bool)
        self.wifiHotspotSsid = str(leer("wifiHotspotSsid", str)).strip()[:32] or PARAMETROS_POR_DEFECTO["wifiHotspotSsid"]
        self.wifiHotspotClave = leer("wifiHotspotClave", str)
        if not 8 <= len(self.wifiHotspotClave) <= 63:
            print("! wifiHotspotClave debe tener 8-63 caracteres; se usa la clave por defecto.")
            self.wifiHotspotClave = PARAMETROS_POR_DEFECTO["wifiHotspotClave"]
        self.wifiEsperaInicial = constrain(leer("wifiEsperaInicial", int), 10, 600)
        self.wifiReintento = constrain(leer("wifiReintento", int), 30, 3600)

        # Referencias de color: solo se aceptan claves conocidas con cuatro valores enteros,
        # y solo si se tomaron con la configuración actual del sensor
        self.coloresRef = {}
        referencias = datos.get("coloresRef", PARAMETROS_POR_DEFECTO["coloresRef"])
        if datos.get("versionReferencias") != VERSION_REFERENCIAS and referencias:
            print("-> Referencias de color tomadas con otra ganancia del sensor: descartadas.")
            referencias = {}
        if isinstance(referencias, dict):
            for clave, valores in referencias.items():
                if clave in COLORES_REFERENCIA and isinstance(valores, list) and len(valores) == 4:
                    try:
                        self.coloresRef[clave] = [int(v) for v in valores]
                    except (TypeError, ValueError):
                        pass

    def guardarParametros(self):
        """Guarda los parámetros desde fuera del lock. Dentro de actualizar() se usa
        instantaneaParametros() con el lock tomado y escribirParametros() ya sin él."""
        with self.lock:
            instantanea = self.instantaneaParametros()
        self.escribirParametros(instantanea)

    def instantaneaParametros(self):
        """Copia de los parámetros a guardar. Se llama con self.lock tomado; es rápida (sin disco)."""
        self.versionParametros += 1
        datos = {
            "kp": self.Kp,
            "ki": self.Ki,
            "kd": self.Kd,
            "vBase": self.velocidadBase,
            "vMax": self.velocidadMax,
            "vBaseRapida": self.velocidadBaseRapida,
            "vMaxRapida": self.velocidadMaxRapida,
            "rapido": self.perfilRapido,
            "balance": self.balanceMotores,
            "fPwm": self.frecuenciaPWM,
            "giros": self.girosHabilitados,
            "umbral": self.umbralGiro,
            "bNeo": self.brilloNeoPixel,
            "bTCS": self.brilloLED_TCS,
            "coloresRef": self.coloresRef,
            "versionReferencias": VERSION_REFERENCIAS,
            "margenColor": self.margenColor,
            "confirmColor": self.confirmColor,
            "intervaloColor": self.intervaloColor,
            "frenoCurva": self.frenoCurva,
            "perdidaLinea": self.tiempoPerdidaLinea,
            "rectoPerdida": self.tiempoRectoPerdida,
            "vMinima": self.velocidadMinima,
            "bifConfirm": self.bifConfirmMs,
            "bifAprox": self.bifAproxMs,
            "balanceReversa": self.balanceReversa,
            "velReversa": self.velReversa,
            "calibVelocidad": self.calibVelocidad,
            "calibKick": self.calibKickMs,
            "calibGiroMax": self.calibGiroMaxMs,
            "calibPasadas": self.calibPasadas,
            "calibVueltas": self.calibVueltas,
            "colores": self.coloresHabilitados,
            "wifiHotspotSsid": self.wifiHotspotSsid,
            "wifiHotspotClave": self.wifiHotspotClave,
            "wifiEsperaInicial": self.wifiEsperaInicial,
            "wifiReintento": self.wifiReintento,
        }
        return self.versionParametros, datos

    def escribirParametros(self, instantanea):
        """Escribe una instantánea en config.json. No debe llamarse con self.lock tomado:
        una escritura lenta en la tarjeta SD retrasaría las órdenes de motor."""
        version, datos = instantanea
        with self.lockArchivo:
            if version <= self.ultimaVersionEscrita:
                return  # Ya se escribió una más nueva
            # Escritura atómica: un corte de corriente no deja el archivo a medias
            temporal = self.archivoConfig + ".tmp"
            try:
                with open(temporal, "w", encoding="utf-8") as f:
                    json.dump(datos, f, indent=2)
                os.replace(temporal, self.archivoConfig)
                self.ultimaVersionEscrita = version
            except OSError as e:
                print(f"! No se pudo guardar {self.archivoConfig}: {e}")

    def configWifi(self):
        return {
            "wifiHotspotSsid": self.wifiHotspotSsid,
            "wifiHotspotClave": self.wifiHotspotClave,
            "wifiEsperaInicial": self.wifiEsperaInicial,
            "wifiReintento": self.wifiReintento,
        }

    # -----------------------------------------------------------------
    # Wi-Fi: los cambios de red solo se permiten con el carrito detenido
    # -----------------------------------------------------------------

    def puedeCambiarRed(self):
        # La llama el gestor Wi-Fi desde su hilo o desde un manejador HTTP, sin el lock tomado
        with self.lock:
            return not self.robotActivo and not self.calibrando

    def wifiOcupado(self):
        return self.wifi is not None and self.wifi.ocupado()

    def estadoWifi(self):
        if self.wifi is None:
            datos = {"modo": "DESACTIVADO", "ssid": None, "ip": None, "redes": [],
                     "guardadas": [], "probando": None, "ultimoError": None}
        else:
            datos = self.wifi.estado()
        datos["bloqueado"] = self.robotActivo or self.calibrando
        return datos

    # -----------------------------------------------------------------
    # Órdenes al ESP32
    # -----------------------------------------------------------------

    def encolar(self, cuerpo):
        self.comandosPendientes.append(armarTrama(cuerpo))

    def actualizarLEDEstado(self):
        if self.calibrando:
            self.encolar(f"N,0,0,{self.brilloNeoPixel}")
        elif self.robotActivo:
            self.encolar(f"N,0,{self.brilloNeoPixel},0")
        else:
            self.encolar(f"N,{self.brilloNeoPixel},0,0")

    def enviarConfiguracionESP(self):
        self.encolar(f"F,{self.frecuenciaPWM}")
        self.encolar(f"L,{self.brilloLED_TCS}")
        self.encolar(f"I,{self.intervaloColor}")
        self.actualizarLEDEstado()

    def detenerRobot(self, motivo=None):
        """Detiene el carrito. Con motivo, queda anotado por qué (solo si estaba en marcha)."""
        if motivo and self.robotActivo:
            self.motivoParada = motivo
        self.robotActivo = False
        self.inicioPerdidaLinea = None
        self.faseGiro = None
        self.cancelarCalibracion()
        self.reiniciarAccionesColor()
        self.actualizarLEDEstado()

    def enlaceListo(self):
        return self.esp32Detectado and self.ultimaTramaSensores is not None

    # -----------------------------------------------------------------
    # Telemetría del enlace: sirve para saber si la Pi responde a tiempo (el ESP32 manda
    # una trama S cada 10 ms y espera una orden M por cada una)
    # -----------------------------------------------------------------

    def reiniciarEstadisticasEnlace(self):
        self.statTramasS = 0
        self.statIntervaloMax = 0.0
        self.statTardias = 0
        self.statMuyTardias = 0
        self.statLatenciaMax = 0.0
        self.statLatenciaSuma = 0.0
        self.statLatenciaN = 0

    def registrarTramaS(self, ahora):
        """Cuenta una trama S y mide el tiempo desde la anterior (se llama antes de actualizar ultimaTramaSensores)."""
        self.statTramasS += 1
        if self.ultimaTramaSensores is None:
            return
        intervalo = ahora - self.ultimaTramaSensores
        self.statIntervaloMax = max(self.statIntervaloMax, intervalo)
        if intervalo > TRAMA_TARDIA:
            self.statTardias += 1
        if intervalo > TRAMA_MUY_TARDIA:
            self.statMuyTardias += 1

    def registrarLatencia(self, segundos):
        """Tiempo desde que se leyó una trama S hasta que su orden M está lista para escribirse."""
        self.statLatenciaMax = max(self.statLatenciaMax, segundos)
        self.statLatenciaSuma += segundos
        self.statLatenciaN += 1

    def estadisticasEnlace(self):
        media = self.statLatenciaSuma / self.statLatenciaN if self.statLatenciaN else 0.0
        return {
            "tramasS": self.statTramasS,
            "tardias": self.statTardias,
            "muyTardias": self.statMuyTardias,
            "intervaloMaxMs": round(self.statIntervaloMax * 1000, 1),
            "latenciaMaxMs": round(self.statLatenciaMax * 1000, 1),
            "latenciaMediaMs": round(media * 1000, 2),
        }

    # -----------------------------------------------------------------
    # Tramas que llegan del ESP32
    # -----------------------------------------------------------------

    def procesarLinea(self, linea, ahora):
        """Devuelve (pwmIzq, pwmDer) si la línea era una trama de sensores."""
        linea = bytes(linea).strip()
        if not linea:
            return None
        if linea.startswith(b"#"):
            print("[ESP32]", linea[1:].decode("utf-8", "replace").strip())
            return None

        cuerpo = verificarTrama(linea)
        with self.lock:
            if cuerpo is None:
                self.tramasErroneas += 1
                return None
            try:
                return self.interpretarTrama(cuerpo, ahora)
            except ValueError:
                self.tramasErroneas += 1
                return None

    def interpretarTrama(self, cuerpo, ahora):
        tipo = cuerpo[:1]

        if tipo == "S":  # S,ext0,lat1,cIzq2,centro3,cDer4,lat5,ext6
            campos = cuerpo.split(",")
            if len(campos) != 8:
                raise ValueError(cuerpo)
            self.lecturasIR = [int(c) for c in campos[1:]]
            self.registrarTramaS(ahora)
            self.ultimaTramaSensores = ahora
            return self.pasoControl(ahora)

        if tipo == "C":  # C,r,g,b,c
            campos = cuerpo.split(",")
            if len(campos) != 5:
                raise ValueError(cuerpo)
            self.rgbR, self.rgbG, self.rgbB, self.rgbC = (int(c) for c in campos[1:])
            self.ultimasLecturasRGB.append((self.rgbR, self.rgbG, self.rgbB, self.rgbC))
            self.colorDetectado = self.clasificarColor(self.rgbR, self.rgbG, self.rgbB, self.rgbC)
            self.procesarColorAccion(ahora)
            return None

        if tipo in ("H", "I"):  # H|I,uptime,tcs,errores,causa
            campos = cuerpo.split(",", 4)
            if len(campos) != 5:
                raise ValueError(cuerpo)
            uptime = int(campos[1])
            reinicio = tipo == "H" or (self.esp32Detectado and uptime < self.uptimeESP)
            if reinicio and self.esp32Detectado:
                print(f"! REINICIO DEL ESP32 DETECTADO: {campos[4]}")
            if reinicio or not self.esp32Detectado:
                # (Re)conexión: el robot siempre arranca detenido y el ESP32 recibe la configuración
                if self.robotActivo:
                    self.motivoParada = "REINICIO DEL ESP32"
                self.esp32Detectado = True
                self.robotActivo = False
                self.inicioPerdidaLinea = None
                self.faseGiro = None
                self.cancelarCalibracion()
                self.reiniciarAccionesColor()
                self.enviarConfiguracionESP()
                print(f"-> ESP32 conectado. Causa de su último reinicio: {campos[4]}")
            self.uptimeESP = uptime
            self.tcsConectado = campos[2] == "1"
            self.erroresESP = int(campos[3])
            self.causaReinicioStr = campos[4]
            return None

        raise ValueError(cuerpo)

    def vigilarEnlace(self, ahora):
        if self.ultimaTramaSensores is not None and ahora - self.ultimaTramaSensores > TIMEOUT_ENLACE:
            self.ultimaTramaSensores = None
            self.esp32Detectado = False  # Al volver se reenvía la configuración
            self.detenerRobot("ENLACE CON EL ESP32 PERDIDO (sin tramas de sensores)")
            print("! Enlace con el ESP32 perdido: robot detenido.")

    def enlacePerdido(self):
        self.ultimaTramaSensores = None
        self.esp32Detectado = False
        self.comandosPendientes.clear()
        if self.robotActivo:
            self.motivoParada = "ERROR DEL PUERTO SERIE"
        self.robotActivo = False
        self.inicioPerdidaLinea = None
        self.faseGiro = None
        self.cancelarCalibracion()
        self.reiniciarAccionesColor()

    def tomarSalida(self, motores, ahora):
        """Bytes a escribir en el puerto: la orden de motores primero y luego lo pendiente."""
        with self.lock:
            self.vigilarEnlace(ahora)
            salida = b""
            if motores is not None:
                self.registrarLatencia(time.monotonic() - ahora)
                salida += armarTrama("M,%d,%d" % motores)
            salida += b"".join(self.comandosPendientes)
            self.comandosPendientes.clear()
            return salida

    # -----------------------------------------------------------------
    # Control: se ejecuta una vez por cada trama S (cada 10 ms)
    # -----------------------------------------------------------------

    def pasoControl(self, ahora):
        extIzq, irLatIzq, irCentIzq, irCentro, irCentDer, irLatDer, extDer = self.lecturasIR

        if self.calibrando:
            return self.avanzarCalibracion(extIzq, extDer, bool(irCentIzq or irCentro or irCentDer), ahora)

        # El botón del dashboard (giros / girosHabilitados) activa o desactiva todo lo de la bifurcación Y:
        # detectar y contar, bajar la velocidad con la marca y tomar la rama
        yDetectada = self.detectarBifurcacionY(ahora) if self.girosHabilitados else False

        if not self.robotActivo:
            self.faseGiro = None
            self.inicioRecto = None
            self.reiniciarAproximacion()
            return self.moverMotores(0, 0)

        # El tiempo sin línea solo cuenta siguiendo la línea: ni en giros ni en acciones por color
        if self.faseGiro is not None:
            self.inicioPerdidaLinea = None
            self.inicioRecto = None
            return self.avanzarGiro(irCentro, ahora)

        if self.accionColor is not None:
            self.inicioPerdidaLinea = None
            self.inicioRecto = None
            motores = self.avanzarAccionColor(ahora)
            if motores is not None:
                return motores

        if self.vigilarPerdidaLinea(irLatIzq + irCentIzq + irCentro + irCentDer + irLatDer, ahora):
            return self.moverMotores(0, 0)

        # Marca de bifurcación (los exteriores leen por ENCIMA del umbral) y toma de la rama en la Y
        if self.girosHabilitados:
            self.procesarMarcaBifurcacion(extIzq, extDer, ahora)
            self.gestionarBifurcacion(yDetectada, ahora)
        elif self.aproximando or self.ramaDireccion is not None:
            self.reiniciarAproximacion()

        interseccionDetectada = irLatIzq == 1 and irLatDer == 1

        if GIROS_ACTIVOS and self.girosHabilitados and interseccionDetectada:
            self.iniciarGiro(self.direccionProximoGiro, ahora)
            self.direccionProximoGiro = -1
            return self.avanzarGiro(irCentro, ahora)

        if self.rectoSinLinea(irLatIzq + irCentIzq + irCentro + irCentDer + irLatDer, ahora):
            # Línea perdida de golpe yendo centrado: sin corrección, solo la compensación de los motores
            self.correccionPID = 0
            self.error = 0
        else:
            # Tomando una rama de la Y: se ignoran los sensores del lado contrario para que el PID la siga
            # (solo mientras se ven las dos ramas: si ya no hay hueco, un falso positivo no puede dejarlo ciego)
            latI, cI, cD, latD = irLatIzq, irCentIzq, irCentDer, irLatDer
            if self.ramaDireccion == 1 and self.bifHuecoVisto:
                latI = cI = 0
            elif self.ramaDireccion == -1 and self.bifHuecoVisto:
                cD = latD = 0
            self.calcularCorreccionPID(latI, cI, irCentro, cD, latD)

        velocidadBase, _ = self.velocidadesPerfil()
        if self.perfilActivoRapido() and self.frenoCurva > 0:
            # Recta rápida, curva más lenta: no baja de la velocidad base del perfil normal
            velocidadBase = max(velocidadBase - self.frenoCurva * abs(self.error), min(self.velocidadBase, velocidadBase))
        if self.aproximando or self.ramaDireccion is not None:
            velocidadBase = min(velocidadBase, self.velocidadMinima)   # Cerca de la Y: velocidad mínima
        baseIzq = velocidadBase + self.balanceMotores
        baseDer = velocidadBase - self.balanceMotores

        velIzq = int(baseIzq + self.correccionPID)
        velDer = int(baseDer - self.correccionPID)

        return self.moverMotores(velIzq, velDer)

    def detectarBifurcacionY(self, ahora):
        """Cuenta una bifurcación en Y cuando el tronco se parte en dos líneas con un hueco en el centro.
        Solo mira los 5 sensores digitales (1 = línea) y no mueve los motores. Cuenta cada Y una sola vez:
        hasta que el hueco desaparece BIF_REARME segundos no vuelve a armarse."""
        latIzq, cIzq, centro, cDer, latDer = self.lecturasIR[1:6]
        activos = latIzq + cIzq + centro + cDer + latDer
        # Hueco débil: centro sin línea con línea a ambos lados (sensores centrales vecinos o laterales).
        # Hueco fuerte: además los DOS laterales ven línea, es decir, hay dos líneas separadas por al menos
        # 4 sensores: una línea gruesa con el sensor central parpadeando no lo produce nunca.
        hueco = centro == 0 and (latIzq or cIzq) and (cDer or latDer)
        fuerte = centro == 0 and latIzq and latDer
        self.bifHuecoVisto = bool(hueco)

        if centro == 1 and activos <= 3:
            self.bifTroncoVisto = ahora      # Una sola línea bajo el eje: el tronco de la Y

        if not hueco:
            self.bifHuecoDesde = None
            if self.bifContada:
                if self.bifSinHuecoDesde is None:
                    self.bifSinHuecoDesde = ahora
                elif ahora - self.bifSinHuecoDesde >= BIF_REARME:
                    self.bifContada = False
                    self.bifSinHuecoDesde = None
            return False

        self.bifSinHuecoDesde = None
        if self.bifContada:
            return False
        if self.bifHuecoDesde is None:
            if self.bifTroncoVisto is None or ahora - self.bifTroncoVisto > BIF_TRONCO_VENTANA:
                return False                 # Hueco sin tronco antes: no es una Y
            self.bifHuecoDesde = ahora
        duracion = ahora - self.bifHuecoDesde
        if (fuerte and duracion >= BIF_CONFIRMACION) or duracion >= self.bifConfirmMs / 1000:
            self.conteoBifurcaciones += 1
            self.bifContada = True
            self.bifUltimoPatron = " ".join(str(int(s)) for s in (latIzq, cIzq, centro, cDer, latDer))
            nivel = "fuerte" if fuerte else "débil"
            self.anotarEventoBif(f"Y n.º {self.conteoBifurcaciones} ({nivel}, {round(duracion * 1000)} ms): {self.bifUltimoPatron}", ahora)
            print(f"-> Bifurcación Y detectada (n.º {self.conteoBifurcaciones}, {nivel}, sensores {self.bifUltimoPatron})")
            return True
        return False

    def anotarEventoBif(self, texto, ahora):
        """Guarda los últimos eventos de bifurcación (marcas, Y, ramas) para verlos en el dashboard."""
        if self.bifT0 is None:
            self.bifT0 = ahora
        self.bifEventos.append(f"+{ahora - self.bifT0:.2f} s  {texto}")
        del self.bifEventos[:-BIF_EVENTOS_MAX]
    def reiniciarAproximacion(self):
        """Olvida la marca y la rama en curso (al parar, al arrancar o al expirar la aproximación)."""
        self.marcaLado = None
        self.marcaDesde = None
        self.aproximando = False
        self.ramaDireccion = None
        self.ramaPorMarca = False
        self.ramaSinHuecoDesde = None
        self.direccionProximoGiro = BIF_DIRECCION_DEFECTO
        self.ignorarMarcaLado = None
        self.ignorarVista = False

    def procesarMarcaBifurcacion(self, extIzq, extDer, ahora):
        """Marca negra previa a la Y: un sensor exterior por encima de su umbral, seguido
        BIF_MARCA_CONFIRMACION s. Fija el lado de la próxima rama y empieza la aproximación lenta.
        Si ven marca los dos a la vez (una línea que cruza) es ambiguo y se ignora."""
        umbralIzq, umbralDer = self.umbralesExteriores()
        izq, der = extIzq > umbralIzq, extDer > umbralDer
        if self.ignorarMarcaLado is not None:
            # Esperando la unión de las ramas: las marcas del lado contrario a la rama tomada no valen
            transcurrido = ahora - self.ignorarDesde
            nombre = "izquierda" if self.ignorarMarcaLado == -1 else "derecha"
            sobre = izq if self.ignorarMarcaLado == -1 else der
            if transcurrido > BIF_UNION_MAX:
                self.anotarEventoBif(f"No vio la unión de las ramas en {BIF_UNION_MAX:.0f} s: vuelve a atender las marcas de la {nombre}", ahora)
                self.ignorarMarcaLado = None
            elif transcurrido >= BIF_UNION_MIN:
                if sobre:
                    self.ignorarVista = True
                elif self.ignorarVista:
                    self.anotarEventoBif(f"Unión de las ramas vista y superada (sensor {nombre}): ya no la confunde con una marca", ahora)
                    self.ignorarMarcaLado = None
            if self.ignorarMarcaLado == -1:
                izq = False
            elif self.ignorarMarcaLado == 1:
                der = False
        lado = -1 if (izq and not der) else (1 if (der and not izq) else 0)
        if lado == 0:
            self.marcaLado = None
            self.marcaDesde = None
            return
        if self.marcaLado != lado:
            self.marcaLado = lado
            self.marcaDesde = ahora
        elif ahora - self.marcaDesde >= BIF_MARCA_CONFIRMACION and self.ramaDireccion is None:
            if not self.aproximando or self.direccionProximoGiro != lado:
                self.anotarEventoBif(f"Marca {'izquierda' if lado == -1 else 'derecha'} (exterior {extIzq if lado == -1 else extDer}, umbral {umbralIzq if lado == -1 else umbralDer})", ahora)
            self.direccionProximoGiro = lado
            self.aproximando = True
            self.inicioAproximacion = ahora      # Mientras siga sobre la marca el plazo se renueva

    def gestionarBifurcacion(self, yDetectada, ahora):
        """Aproximación (velocidad mínima) -> Y detectada -> toma de la rama -> vuelta a la velocidad normal."""
        if self.aproximando and ahora - self.inicioAproximacion > self.bifAproxMs / 1000:
            print("! Marca de bifurcación sin Y: se olvida y vuelve a la velocidad normal.")
            self.anotarEventoBif("Marca sin Y: se olvida", ahora)
            self.reiniciarAproximacion()
        if yDetectada and self.ramaDireccion is None:
            self.ramaDireccion = self.direccionProximoGiro
            self.ramaPorMarca = self.aproximando
            self.aproximando = False
            self.inicioRama = ahora
            self.ramaSinHuecoDesde = None
            lado = "derecha" if self.ramaDireccion == 1 else "izquierda"
            print(f"-> Y: toma la rama de la {lado} ({'por la marca' if self.ramaPorMarca else 'por defecto, sin marca'})")
            self.anotarEventoBif(f"Toma la rama de la {lado} ({'marca' if self.ramaPorMarca else 'por defecto'})", ahora)
        if self.ramaDireccion is not None:
            if self.bifHuecoVisto:
                self.ramaSinHuecoDesde = None
            elif self.ramaSinHuecoDesde is None:
                self.ramaSinHuecoDesde = ahora
            terminada = (self.ramaSinHuecoDesde is not None and ahora - self.ramaSinHuecoDesde >= BIF_RAMA_SALIDA)
            if terminada or ahora - self.inicioRama >= BIF_RAMA_MAX:
                self.anotarEventoBif("Rama tomada" if terminada else "Rama: tiempo máximo", ahora)
                lado = self.ramaDireccion
                self.reiniciarAproximacion()     # Rama tomada: velocidad normal y de nuevo sin marca (izquierda por defecto)
                # Las ramas se vuelven a unir: la rama que no se tomó aparecerá en el sensor del lado contrario
                self.ignorarMarcaLado = -lado
                self.ignorarDesde = ahora
                self.ignorarVista = False

    def estadoBifurcacion(self):
        lado = {-1: "IZQUIERDA", 1: "DERECHA"}
        if not self.girosHabilitados:
            return "DETECCIÓN DESACTIVADA"
        if self.ramaDireccion is not None:
            return f"TOMANDO LA RAMA {lado[self.ramaDireccion]} ({'marca' if self.ramaPorMarca else 'por defecto'})"
        if self.aproximando:
            return f"APROXIMANDO A LA Y (marca {lado[self.direccionProximoGiro]}, vel. mínima)"
        if self.ignorarMarcaLado is not None:
            return f"SIGUIENDO LA LÍNEA (esperando la unión de las ramas: ignora marcas de la {lado[self.ignorarMarcaLado]})"
        return "SIGUIENDO LA LÍNEA"

    def reiniciarBifurcaciones(self):
        self.conteoBifurcaciones = 0
        self.bifEventos = []
        self.bifT0 = None
        self.bifUltimoPatron = "-"
        self.bifHuecoDesde = None
        self.bifContada = False
        self.bifSinHuecoDesde = None

    def rectoSinLinea(self, activos, ahora):
        """True mientras debe seguir recto sin corregir: ningún sensor digital ve la línea desde hace
        menos de rectoPerdida ms y el carrito iba casi centrado cuando la perdió. Después (o si ya iba
        torcido) devuelve False y el PID sigue como siempre, hacia el último lado donde vio la línea."""
        if activos > 0 or self.tiempoRectoPerdida <= 0:
            self.inicioRecto = None
            return False
        if self.inicioRecto is None:
            self.inicioRecto = ahora
            self.rectoPermitido = abs(self.ultimoError) <= RECTO_ERROR_MAX
            if self.rectoPermitido:
                self.rectosSinLinea += 1
        return self.rectoPermitido and (ahora - self.inicioRecto) * 1000 < self.tiempoRectoPerdida

    def vigilarPerdidaLinea(self, activos, ahora):
        """Detiene el carrito si lleva tiempoPerdidaLinea ms sin que ningún sensor digital vea la
        línea (se salió de la pista). Devuelve True si acaba de detenerlo. 0 = desactivado."""
        if activos > 0:
            self.inicioPerdidaLinea = None
            return False
        if self.inicioPerdidaLinea is None:
            self.inicioPerdidaLinea = ahora
        if self.tiempoPerdidaLinea > 0 and (ahora - self.inicioPerdidaLinea) * 1000 >= self.tiempoPerdidaLinea:
            print(f"! Línea perdida durante {self.tiempoPerdidaLinea} ms: robot detenido.")
            self.detenerRobot(f"PÉRDIDA DE LÍNEA (más de {self.tiempoPerdidaLinea} ms sin verla)")
            return True
        return False

    def calcularCorreccionPID(self, latIzq, cIzq, centro, cDer, latDer):
        self.error = self.calcularError(latIzq, cIzq, centro, cDer, latDer)

        self.integral = constrain(self.integral + self.error, -50, 50)
        self.derivativa = self.error - self.ultimoError

        self.correccionPID = (self.Kp * self.error) + (self.Ki * self.integral) + (self.Kd * self.derivativa)
        self.ultimoError = self.error
        return self.correccionPID

    # Promedio ponderado: da -4..4 igual que la tabla de patrones original,
    # pero también cubre patrones que antes caían en 0 (ej. 1 1 1 0 0 -> -2)
    def calcularError(self, latIzq, cIzq, centro, cDer, latDer):
        activos = latIzq + cIzq + centro + cDer + latDer
        if activos == 0:
            return self.ultimoError  # Línea perdida

        suma = (-4 * latIzq) + (-2 * cIzq) + (2 * cDer) + (4 * latDer)
        return int(suma / activos)  # Trunca hacia 0 como la división entera de C

    # El perfil elegido en el dashboard, invertido si una acción de color lo cambió en esta carrera
    def perfilActivoRapido(self):
        return self.perfilRapido != self.perfilCambiadoPorColor

    # Perfil de velocidad activo: (velocidad base, velocidad máxima)
    def velocidadesPerfil(self):
        if self.perfilActivoRapido():
            return self.velocidadBaseRapida, self.velocidadMaxRapida
        return self.velocidadBase, self.velocidadMax

    def moverMotores(self, pwmIzq, pwmDer):
        _, velocidadMax = self.velocidadesPerfil()
        pwmIzq = constrain(pwmIzq, -velocidadMax, velocidadMax)
        pwmDer = constrain(pwmDer, -velocidadMax, velocidadMax)
        return pwmIzq, pwmDer

    # La maniobra de giro original (bloqueante, con delay) como máquina de
    # estados: avanza una vez por trama, así el dashboard y PARAR siguen funcionando
    def iniciarGiro(self, direccion, ahora):
        self.direccionGiro = direccion
        self.faseGiro = "PARADA"
        self.inicioFase = ahora

    def avanzarGiro(self, centro, ahora):
        # inicioFase avanza lo que dura cada fase, así no se acumula el retraso de las tramas
        if self.faseGiro == "PARADA" and ahora - self.inicioFase >= GIRO_PARADA:
            self.faseGiro, self.inicioFase = "AVANCE", self.inicioFase + GIRO_PARADA
        if self.faseGiro == "AVANCE" and ahora - self.inicioFase >= GIRO_AVANCE:
            self.faseGiro, self.inicioFase = "CIEGO", self.inicioFase + GIRO_AVANCE
        if self.faseGiro == "CIEGO" and ahora - self.inicioFase >= GIRO_CIEGO:
            self.faseGiro, self.inicioFase = "BUSQUEDA", self.inicioFase + GIRO_CIEGO
        if self.faseGiro == "BUSQUEDA" and (centro == 1 or ahora - self.inicioFase >= GIRO_BUSQUEDA_MAX):
            self.faseGiro = None
            self.ultimoError = 0
            self.integral = 0
            return self.moverMotores(0, 0)

        velocidadBase, _ = self.velocidadesPerfil()
        if self.faseGiro == "PARADA":
            return self.moverMotores(0, 0)
        if self.faseGiro == "AVANCE":
            return self.moverMotores(velocidadBase, velocidadBase)
        if self.direccionGiro == -1:
            return self.moverMotores(-velocidadBase, velocidadBase)
        return self.moverMotores(velocidadBase, -velocidadBase)

    # -----------------------------------------------------------------
    # Calibración de los sensores exteriores (máquina de estados no
    # bloqueante, como el giro): mide el mínimo y el máximo de cada sensor
    # y pone el umbral de cada uno en el punto medio
    # -----------------------------------------------------------------

    def umbralesExteriores(self):
        if self.umbralIzq is None:
            return self.umbralGiro, self.umbralGiro  # Sin calibrar: umbral manual
        return self.umbralIzq, self.umbralDer

    def iniciarCalibracion(self, ahora):
        self.calibrando = True
        self.calibracionValida = False
        self.inicioCalibracion = ahora
        self.calibViendo = None
        self.calibBajoDesde = None
        self.calibContadas = 0
        self.detalleCalibracion = ""
        self.calibMin = [4095, 4095]
        self.calibMax = [0, 0]
        self.resultadoCalibracion = "CALIBRANDO..."
        self.actualizarLEDEstado()

    def avanzarCalibracion(self, extIzq, extDer, viendoLinea, ahora):
        """Un paso del giro de 360°. viendoLinea: alguno de los tres sensores centrales ve la línea."""
        for i, valor in enumerate((extIzq, extDer)):
            self.calibMin[i] = min(self.calibMin[i], valor)
            self.calibMax[i] = max(self.calibMax[i], valor)

        transcurrido = ahora - self.inicioCalibracion

        if self.calibViendo is None:
            # Primera trama: la vuelta se cuenta desde la línea, así que hay que empezar sobre ella
            if not viendoLinea:
                self.terminarCalibracion(False, "FALLÓ: el sensor central no ve la línea. Coloca el carrito sobre ella y repite")
                return self.moverMotores(0, 0)
            self.calibViendo = True
        elif viendoLinea and not self.calibViendo:
            # Volvió a ver la línea. Una pérdida muy corta es parpadeo del sensor, no una pasada
            if self.calibBajoDesde is not None and ahora - self.calibBajoDesde >= CALIB_REBOTE:
                self.calibContadas += 1
            self.calibViendo = True
        elif not viendoLinea and self.calibViendo:
            self.calibViendo = False
            self.calibBajoDesde = ahora

        # Todas las vueltas completas: se detiene en el borde de la línea, muy cerca de donde empezó
        pasadasTotales = self.calibVueltas * self.calibPasadas
        if self.calibContadas >= pasadasTotales:
            self.terminarCalibracion(None, transcurrido=transcurrido)
            return self.moverMotores(0, 0)
        if transcurrido >= self.calibGiroMaxMs / 1000:
            self.terminarCalibracion(False, f"FALLÓ: no completó las {self.calibVueltas} vueltas en {self.calibGiroMaxMs} ms "
                                            f"({self.calibContadas} de {pasadasTotales} pasadas por la línea). "
                                            "Revisa que haya línea delante y detrás, o ponlo en 1 pasada si es el inicio de la pista",
                                     transcurrido=transcurrido)
            return self.moverMotores(0, 0)

        # Gira a calibVelocidad. Golpe de arranque: al empezar, la velocidad máxima del perfil rápido
        # para vencer la inercia (el motor derecho no arranca con un PWM bajo), y luego baja
        velocidad = self.calibVelocidad
        if self.calibKickMs > 0 and transcurrido < self.calibKickMs / 1000:
            velocidad = max(self.calibVelocidad, self.velocidadMaxRapida)
        # Siempre a la izquierda (motor izquierdo atrás, derecho adelante) y sin moverMotores()
        return -velocidad, velocidad

    def terminarCalibracion(self, exito, motivo=None, transcurrido=None):
        """exito None = decidir por el contraste (la vuelta se completó). exito False = fallo con motivo."""
        self.calibrando = False
        contrastes = [self.calibMax[i] - self.calibMin[i] for i in range(2)]
        duracion = f"{self.calibVueltas} vueltas en {transcurrido:.1f} s, " if transcurrido is not None else ""
        self.detalleCalibracion = f"{duracion}contraste izq {contrastes[0]} / der {contrastes[1]}"
        if exito is None:
            exito = min(contrastes) >= CALIB_CONTRASTE_MIN
            if not exito:
                motivo = (f"FALLÓ: poco contraste (izq {contrastes[0]}, "
                          f"der {contrastes[1]}; mínimo {CALIB_CONTRASTE_MIN})")
        if exito:
            self.umbralIzq = (self.calibMin[0] + self.calibMax[0]) // 2
            self.umbralDer = (self.calibMin[1] + self.calibMax[1]) // 2
            self.calibracionValida = True
            self.resultadoCalibracion = "OK"
            print(f"-> Calibración correcta: umbral izq {self.umbralIzq}, der {self.umbralDer}")
        else:
            # Se conservan los umbrales anteriores, pero no habilita INICIAR
            self.resultadoCalibracion = motivo
            print(f"! Calibración fallida: {motivo}")
        self.actualizarLEDEstado()

    def cancelarCalibracion(self):
        if self.calibrando:
            self.calibrando = False
            self.resultadoCalibracion = "CANCELADA"

    # -----------------------------------------------------------------
    # Acciones por color: se disparan con las tramas C (cada 100 ms) y,
    # como el giro, avanzan una vez por trama S sin bloquear
    # -----------------------------------------------------------------

    # -----------------------------------------------------------------
    # Clasificación de color
    # -----------------------------------------------------------------

    def clasificacionPorReferencias(self):
        return all(clave in self.coloresRef for clave in COLORES_REFERENCIA)

    def clasificarColor(self, r, g, b, c):
        if not self.clasificacionPorReferencias():
            return identificarColor(r, g, b, c)  # Umbrales fijos originales
        if c > 9800:
            return "SATURADO (BAJAR LED)"

        # Rasgos: tono (R, G y B como fracción de su suma) y brillo relativo al fondo
        brilloFondo = max(self.coloresRef["FONDO"][3], 1)

        def rasgos(r, g, b, c):
            total = max(r + g + b, 1)
            return r / total, g / total, b / total, c / brilloFondo

        medido = rasgos(r, g, b, c)

        # Con pocas cuentas (la línea negra) el tono es puro ruido: su peso baja en
        # proporción al brillo por debajo del color de referencia más oscuro
        brilloColorMasOscuro = min(rasgos(*self.coloresRef[clave])[3] for clave in ("ROJO", "VERDE", "AZUL"))
        pesoTono = PESO_TONO * min(1.0, medido[3] / max(brilloColorMasOscuro, 1e-6))

        mejorClave, mejorDistancia = None, None
        for clave, referencia in self.coloresRef.items():
            ref = rasgos(*referencia)
            distancia = (pesoTono * sum((medido[i] - ref[i]) ** 2 for i in range(3))
                         + (medido[3] - ref[3]) ** 2)
            if mejorDistancia is None or distancia < mejorDistancia:
                mejorClave, mejorDistancia = clave, distancia

        # Diagnóstico para el dashboard: desvío respecto al color de acción más parecido
        desvios = {clave: self.desvioReferencia(clave, (r, g, b, c)) for clave in COLORES_ACCION}
        self.colorMasParecido = min(desvios, key=desvios.get)
        self.desvioColor = round(desvios[self.colorMasParecido])

        # Un color de acción solo se acepta si la lectura cae dentro del margen de SU referencia
        if mejorClave in COLORES_ACCION and desvios[mejorClave] > self.margenColor:
            return FUERA_DE_MARGEN
        return COLORES_REFERENCIA[mejorClave]

    def desvioReferencia(self, clave, lectura):
        """Desvío máximo en % entre la lectura y la referencia, canal a canal (R, G, B y CLEAR)."""
        referencia = self.coloresRef[clave]
        return max(abs(medido - ref) * 100.0 / max(ref, CUENTAS_MIN_DESVIO)
                   for medido, ref in zip(lectura, referencia))

    def reiniciarAccionesColor(self):
        self.accionColor = None
        self.perfilCambiadoPorColor = False
        self.colorBloqueado = None
        self.colorIgnorarUnaVez = None
        self.colorCandidato = None
        self.lecturasCandidato = 0

    def procesarColorAccion(self, ahora):
        # Sin las cinco referencias la clasificación automática confunde el fondo
        # blanco con ROJO: en ese caso los colores no disparan acciones
        if not self.robotActivo or not self.coloresHabilitados or not self.clasificacionPorReferencias():
            return
        color = self.colorDetectado

        # Confirmación: cuántas lecturas seguidas lleva el mismo resultado
        if color == self.colorCandidato:
            self.lecturasCandidato += 1
        else:
            self.colorCandidato, self.lecturasCandidato = color, 1

        # Un color que ya disparó su acción no vuelve a hacerlo hasta pasar
        # COLOR_REARME s sin verlo: así cada marca dispara una sola vez
        if self.colorBloqueado is not None:
            if self.accionColor is not None or self.faseGiro is not None:
                # Mientras dura la acción (parado o retrocediendo) el bloqueo no se libera:
                # en el borde de la marca la lectura parpadea y volvería a disparar
                self.ultimaVezColorBloqueado = ahora
                return
            if color == self.colorBloqueado:
                self.ultimaVezColorBloqueado = ahora
                if self.colorIgnorarUnaVez == color and self.lecturasCandidato >= self.confirmColor:
                    self.colorIgnorarUnaVez = None  # La pasada que provocó el retroceso ya la cubrió el bloqueo
                return
            if ahora - self.ultimaVezColorBloqueado >= COLOR_REARME:
                self.colorBloqueado = None

        if color not in COLORES_ACCION:
            return
        if self.lecturasCandidato < self.confirmColor:
            return  # Aún sin confirmar: un pico de ruido aislado no dispara nada
        if self.faseGiro is not None or self.accionColor is not None:
            return  # Ocupado: si al terminar sigue sobre el color, se dispara entonces

        self.colorBloqueado = color
        self.ultimaVezColorBloqueado = ahora
        # Una marca encontrada = una vez por bloqueo, igual que la acción: parado encima o con la
        # lectura parpadeando en el borde no suma de nuevo. Cuenta también al volver a pasar tras RETROCEDER
        self.conteoColores[color] += 1
        if self.colorIgnorarUnaVez == color:
            # Es la marca que provocó el último retroceso: no repetir la acción al volver a pasar
            self.colorIgnorarUnaVez = None
            return

        accion = self.accionesColor[color]
        self.ultimaAccion = f"{color}: {ACCIONES_COLOR[accion]}"
        print(f"-> Color {color}: {ACCIONES_COLOR[accion]}")
        if accion == "PERFIL":
            self.perfilCambiadoPorColor = not self.perfilCambiadoPorColor
        else:
            self.accionColor = accion
            self.inicioAccion = ahora
            if accion == "RETROCEDER":
                self.colorIgnorarUnaVez = color

    def avanzarAccionColor(self, ahora):
        """Motores de la acción en curso, o None si acaba de terminar."""
        duracion = ACCION_PAUSA if self.accionColor == "DETENER" else ACCION_RETROCESO
        if ahora - self.inicioAccion >= duracion:
            self.accionColor = None
            self.ultimoError = 0  # Reanuda el PID limpio, como tras un giro
            self.integral = 0
            self.ultimaVezColorBloqueado = ahora  # El rearme cuenta desde que el carrito vuelve a andar
            return None
        if self.accionColor == "DETENER":
            return self.moverMotores(0, 0)
        # Reversa recta, sin PID (con el arreglo IR delante del eje, corregir con él en reversa es inestable).
        # SIEMPRE a la velocidad base del perfil normal (o velReversa si se fijó), aunque vaya en el rápido:
        # a velocidad rápida el carrito pierde la línea. Al terminar, el perfil activo no cambió,
        # así que sigue a la velocidad que llevaba. El balance de reversa se suma al balance normal:
        # con balanceReversa > 0 la rueda izquierda retrocede más rápido y la parte delantera gira a la izquierda.
        velocidadBase = self.velReversa if self.velReversa > 0 else self.velocidadBase
        ajuste = self.balanceMotores + self.balanceReversa
        return self.moverMotores(-(velocidadBase + ajuste), -(velocidadBase - ajuste))

    # -----------------------------------------------------------------
    # Dashboard
    # -----------------------------------------------------------------

    def estado(self):
        with self.lock:
            umbralIzq, umbralDer = self.umbralesExteriores()
            return {
                "ir": list(self.lecturasIR),
                "rgb": {"r": self.rgbR, "g": self.rgbG, "b": self.rgbB, "c": self.rgbC},
                "color": self.colorDetectado,
                "activo": self.robotActivo,
                "giros": self.girosHabilitados,
                "umbral": self.umbralGiro,
                "proxGiro": self.direccionProximoGiro,
                "girando": self.faseGiro is not None,
                "calibrando": self.calibrando,
                "calibrado": self.calibracionValida,
                "resultadoCalib": self.resultadoCalibracion,
                "calib": {
                    "minIzq": self.calibMin[0], "maxIzq": self.calibMax[0],
                    "minDer": self.calibMin[1], "maxDer": self.calibMax[1],
                },
                "umbralIzq": umbralIzq,
                "umbralDer": umbralDer,
                "acciones": dict(self.accionesColor),
                "accionEnCurso": self.accionColor,
                "ultimaAccion": self.ultimaAccion,
                "conteoColores": dict(self.conteoColores),
                "bifurcaciones": self.conteoBifurcaciones,
                "bifPatron": self.bifUltimoPatron,
                "perfilActivoRapido": self.perfilActivoRapido(),
                "kp": self.Kp,
                "ki": self.Ki,
                "kd": self.Kd,
                "vBase": self.velocidadBase,
                "vMax": self.velocidadMax,
                "vBaseRapida": self.velocidadBaseRapida,
                "vMaxRapida": self.velocidadMaxRapida,
                "rapido": self.perfilRapido,
                "balance": self.balanceMotores,
                "fPwm": self.frecuenciaPWM,
                "bNeo": self.brilloNeoPixel,
                "bTCS": self.brilloLED_TCS,
                "coloresRef": dict(self.coloresRef),
                "clasificacionPorReferencias": self.clasificacionPorReferencias(),
                "margenColor": self.margenColor,
                "confirmColor": self.confirmColor,
                "intervaloColor": self.intervaloColor,
                "frenoCurva": self.frenoCurva,
                "perdidaLinea": self.tiempoPerdidaLinea,
                "rectoPerdida": self.tiempoRectoPerdida,
                "vMinima": self.velocidadMinima,
                "bifConfirm": self.bifConfirmMs,
                "bifAprox": self.bifAproxMs,
                "balanceReversa": self.balanceReversa,
                "velReversa": self.velReversa,
                "bifEventos": list(self.bifEventos),
                "bifEstado": self.estadoBifurcacion(),
                "rectosSinLinea": self.rectosSinLinea,
                "calibVelocidad": self.calibVelocidad,
                "calibKick": self.calibKickMs,
                "calibGiroMax": self.calibGiroMaxMs,
                "calibPasadas": self.calibPasadas,
                "calibVueltas": self.calibVueltas,
                "calibDetalle": self.detalleCalibracion,
                "motivoParada": self.motivoParada,
                "enlaceStats": self.estadisticasEnlace(),
                "colores": self.coloresHabilitados,
                "colorMasParecido": self.colorMasParecido,
                "desvioColor": self.desvioColor,
                "causaRst": self.causaReinicioStr or "SIN DATOS DEL ESP32",
                "uptime": self.uptimeESP,
                "enlace": self.enlaceListo(),
                "tcs": self.tcsConectado,
                "tramasMalasPi": self.tramasErroneas,
                "tramasMalasESP": self.erroresESP,
                "uptimePi": int(time.monotonic() - self.inicio),
                "wifi": self.estadoWifi(),
            }

    def actualizar(self, args):
        """Aplica los parámetros recibidos. Devuelve un mensaje de error si se rechazó algo, o None."""
        # Un valor vacío o sin número se rechaza entero, sin aplicar nada (antes valía 0 y se guardaba)
        malos = [clave for clave in CLAVES_ENTERAS if clave in args and not _ENTERO.match(args[clave])]
        malos += [clave for clave in CLAVES_REALES if clave in args and not _REAL.match(args[clave])]
        if malos:
            return f"Valor no numérico en: {', '.join(malos)}. No se aplicó ni se guardó nada."

        instantanea = None
        with self.lock:
            huboCambioParametros = False

            # La relación color-acción solo se cambia con el carrito detenido
            if self.robotActivo:
                for color, clave in COLORES_ACCION.items():
                    if clave in args and args[clave].strip().upper() != (self.accionesColor.get(color) or ""):
                        return ("No se puede cambiar la relación color-acción mientras el carrito está en "
                                "movimiento. Pulsa PARAR y vuelve a INICIAR.")

            if "activo" in args:
                if aEntero(args["activo"]) == 1:
                    # Cada intento exige una calibración correcta previa (se consume al arrancar)
                    # y, con la lectura de colores activada, una acción asignada a cada color
                    acciones = {color: args.get(clave, "").strip().upper() for color, clave in COLORES_ACCION.items()}
                    accionesValidas = all(accion in ACCIONES_COLOR for accion in acciones.values())
                    if not self.coloresHabilitados:
                        acciones = {color: None for color in COLORES_ACCION}
                        accionesValidas = True
                    # Mientras la Pi cambia de red el móvil pierde el dashboard (y el botón PARAR)
                    puedeArrancar = (self.enlaceListo() and self.calibracionValida
                                     and not self.calibrando and accionesValidas
                                     and not self.wifiOcupado())
                    if puedeArrancar and not self.robotActivo:
                        # Arranque limpio: descarta el estado PID de la carrera anterior
                        self.error = 0
                        self.ultimoError = 0
                        self.integral = 0
                        self.derivativa = 0
                        self.accionesColor = acciones
                        self.reiniciarAccionesColor()
                        self.conteoColores = {color: 0 for color in COLORES_ACCION}
                        self.reiniciarBifurcaciones()
                        self.reiniciarAproximacion()
                        self.ultimaAccion = "NINGUNA"
                        self.motivoParada = "NINGUNO"
                        self.inicioPerdidaLinea = None
                        self.inicioRecto = None
                        self.rectosSinLinea = 0
                        self.reiniciarEstadisticasEnlace()
                        self.robotActivo = True
                        self.calibracionValida = False
                else:
                    if self.robotActivo:
                        self.motivoParada = "PARAR MANUAL (desde el dashboard)"
                    self.robotActivo = False
                    self.inicioPerdidaLinea = None
                    self.faseGiro = None
                    self.cancelarCalibracion()
                    self.reiniciarAccionesColor()
                self.actualizarLEDEstado()
            if "calibrar" in args and aEntero(args["calibrar"]) == 1:
                if self.enlaceListo() and not self.robotActivo and not self.calibrando:
                    self.iniciarCalibracion(time.monotonic())
            if "giros" in args:
                self.girosHabilitados = aEntero(args["giros"]) == 1
                huboCambioParametros = True
            if "umbral" in args:
                self.umbralGiro = constrain(aEntero(args["umbral"]), 0, 4095)
                huboCambioParametros = True
            if "kp" in args:
                self.Kp = aReal(args["kp"])
                huboCambioParametros = True
            if "ki" in args:
                self.Ki = aReal(args["ki"])
                huboCambioParametros = True
            if "kd" in args:
                self.Kd = aReal(args["kd"])
                huboCambioParametros = True
            if "vBase" in args:
                self.velocidadBase = constrain(aEntero(args["vBase"]), 0, 255)
                huboCambioParametros = True
            if "vMax" in args:
                self.velocidadMax = constrain(aEntero(args["vMax"]), 0, 255)
                huboCambioParametros = True
            if "vBaseRapida" in args:
                self.velocidadBaseRapida = constrain(aEntero(args["vBaseRapida"]), 0, 255)
                huboCambioParametros = True
            if "vMaxRapida" in args:
                self.velocidadMaxRapida = constrain(aEntero(args["vMaxRapida"]), 0, 255)
                huboCambioParametros = True
            if "rapido" in args:
                self.perfilRapido = aEntero(args["rapido"]) == 1
                huboCambioParametros = True
            if "balance" in args:
                self.balanceMotores = constrain(aEntero(args["balance"]), -100, 100)
                huboCambioParametros = True

            if "fPwm" in args:
                self.frecuenciaPWM = constrain(aEntero(args["fPwm"]), 100, 40000)
                self.encolar(f"F,{self.frecuenciaPWM}")
                huboCambioParametros = True

            if "bNeo" in args:
                self.brilloNeoPixel = constrain(aEntero(args["bNeo"]), 0, 255)
                self.actualizarLEDEstado()
                huboCambioParametros = True
            if "bTCS" in args:
                nuevoBrillo = constrain(aEntero(args["bTCS"]), 0, 255)
                if nuevoBrillo != self.brilloLED_TCS and self.coloresRef:
                    # Las referencias se tomaron con otra luz: ya no sirven
                    self.coloresRef = {}
                    print("-> Brillo del LED del TCS cambiado: referencias de color borradas.")
                self.brilloLED_TCS = nuevoBrillo
                self.encolar(f"L,{self.brilloLED_TCS}")
                huboCambioParametros = True

            if "colores" in args:
                self.coloresHabilitados = aEntero(args["colores"]) == 1
                huboCambioParametros = True
            if "margenColor" in args:
                self.margenColor = constrain(aEntero(args["margenColor"]), 1, 100)
                huboCambioParametros = True
            if "confirmColor" in args:
                self.confirmColor = constrain(aEntero(args["confirmColor"]), 1, 5)
                huboCambioParametros = True
            if "intervaloColor" in args:
                self.intervaloColor = constrain(aEntero(args["intervaloColor"]), 20, 500)
                self.encolar(f"I,{self.intervaloColor}")
                huboCambioParametros = True
            if "frenoCurva" in args:
                self.frenoCurva = constrain(aEntero(args["frenoCurva"]), 0, 100)
                huboCambioParametros = True
            if "perdidaLinea" in args:
                self.tiempoPerdidaLinea = constrain(aEntero(args["perdidaLinea"]), 0, 5000)
                huboCambioParametros = True
            if "rectoPerdida" in args:
                self.tiempoRectoPerdida = constrain(aEntero(args["rectoPerdida"]), 0, 2000)
                huboCambioParametros = True
            if "vMinima" in args:
                self.velocidadMinima = constrain(aEntero(args["vMinima"]), 30, 255)
                huboCambioParametros = True
            if "bifConfirm" in args:
                self.bifConfirmMs = constrain(aEntero(args["bifConfirm"]), 30, 500)
                huboCambioParametros = True
            if "bifAprox" in args:
                self.bifAproxMs = constrain(aEntero(args["bifAprox"]), 500, 15000)
                huboCambioParametros = True
            if "balanceReversa" in args:
                self.balanceReversa = constrain(aEntero(args["balanceReversa"]), -100, 100)
                huboCambioParametros = True
            if "velReversa" in args:
                self.velReversa = constrain(aEntero(args["velReversa"]), 0, 255)
                huboCambioParametros = True
            if "calibVelocidad" in args:
                self.calibVelocidad = constrain(aEntero(args["calibVelocidad"]), 100, 255)
                huboCambioParametros = True
            if "calibKick" in args:
                self.calibKickMs = constrain(aEntero(args["calibKick"]), 0, 300)
                huboCambioParametros = True
            if "calibGiroMax" in args:
                self.calibGiroMaxMs = constrain(aEntero(args["calibGiroMax"]), 2000, 30000)
                huboCambioParametros = True
            if "calibPasadas" in args:
                self.calibPasadas = constrain(aEntero(args["calibPasadas"]), 1, 2)
                huboCambioParametros = True
            if "calibVueltas" in args:
                self.calibVueltas = constrain(aEntero(args["calibVueltas"]), 1, 5)
                huboCambioParametros = True

            # Referencias de color: solo con el robot detenido
            if "guardarColor" in args and not self.robotActivo and not self.calibrando:
                clave = args["guardarColor"].strip().upper()
                if clave in COLORES_REFERENCIA and self.ultimasLecturasRGB:
                    n = len(self.ultimasLecturasRGB)
                    self.coloresRef[clave] = [round(sum(lectura[i] for lectura in self.ultimasLecturasRGB) / n)
                                              for i in range(4)]
                    print(f"-> Referencia de color {clave}: {self.coloresRef[clave]}")
                    huboCambioParametros = True
            if "borrarBifurcaciones" in args and aEntero(args["borrarBifurcaciones"]) == 1:
                self.reiniciarBifurcaciones()
            if "borrarColores" in args and aEntero(args["borrarColores"]) == 1 and not self.robotActivo:
                self.coloresRef = {}
                huboCambioParametros = True

            if huboCambioParametros:
                instantanea = self.instantaneaParametros()

        # El disco se escribe ya sin el lock: una escritura lenta no debe retrasar las órdenes de motor
        if instantanea is not None:
            self.escribirParametros(instantanea)
        return None


# =====================================================================
# CLASIFICACIÓN DE COLOR
# =====================================================================

def identificarColor(r, g, b, c):
    if c < 150:
        return "OSCURO / NEGRO"
    if c > 9800:
        return "SATURADO (BAJAR LED)"

    total = float(r + g + b)
    if total == 0:
        return "DESCONOCIDO"

    normR = r / total
    normG = g / total
    normB = b / total

    if normR > 0.42 and normG < 0.35:
        return "ROJO"
    if normG > normB and (normG - normB) > 0.05:
        return "VERDE"
    if normB >= normG or (normB - normG) > -0.05:
        if normB > 0.32:
            return "AZUL"

    return "BLANCO / OTRO"


# =====================================================================
# HILO DEL ENLACE SERIE
# El ESP32 marca el ritmo: cada trama S produce una orden M de vuelta.
# =====================================================================

def bucleEnlace(cerebro, puerto, baudios):
    avisado = False
    while True:
        ser = serial.Serial()
        ser.port = puerto
        ser.baudrate = baudios
        ser.timeout = 0.05
        ser.dtr = False  # Si el enlace es por USB, evita reiniciar el ESP32 al abrir el puerto
        ser.rts = False
        try:
            ser.open()
        except (serial.SerialException, OSError) as e:
            if not avisado:
                print(f"! No se pudo abrir {puerto}: {e}. Reintentando...")
                avisado = True
            time.sleep(2)
            continue

        avisado = False
        print(f"-> Puerto serie {puerto} abierto a {baudios} baudios.")
        pendiente = bytearray()
        try:
            while True:
                datos = ser.read(ser.in_waiting or 1)
                ahora = time.monotonic()
                motores = None
                if datos:
                    pendiente += datos
                    *lineas, resto = pendiente.split(b"\n")
                    pendiente = resto if len(resto) < 256 else bytearray()
                    # Si se acumularon varias tramas S, todas actualizan el PID
                    # pero solo se envía la orden de la más reciente
                    for linea in lineas:
                        resultado = cerebro.procesarLinea(linea, ahora)
                        if resultado is not None:
                            motores = resultado
                salida = cerebro.tomarSalida(motores, ahora)
                if salida:
                    ser.write(salida)
        except (serial.SerialException, OSError) as e:
            print(f"! Error en el puerto serie: {e}")
            with cerebro.lock:
                cerebro.enlacePerdido()
            ser.close()
            time.sleep(1)


# =====================================================================
# SERVIDOR WEB
# =====================================================================

class ManejadorHTTP(BaseHTTPRequestHandler):
    cerebro = None
    html = b""

    def responder(self, codigo, tipo, cuerpo):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        ruta = urlsplit(self.path).path
        if ruta == "/":
            self.responder(200, "text/html; charset=utf-8", self.html)
        elif ruta == "/estado":
            self.responder(200, "application/json", json.dumps(self.cerebro.estado()).encode())
        else:
            self.responder(404, "text/plain", b"No encontrado")

    def do_POST(self):
        partes = urlsplit(self.path)
        largo = int(self.headers.get("Content-Length") or 0)
        cuerpo = self.rfile.read(largo) if largo else b""
        if partes.path.startswith("/wifi/"):
            # La contraseña llega en el cuerpo, no en la URL, para que no quede en ningún log
            if self.cerebro.wifi is None:
                self.responder(503, "text/plain; charset=utf-8", "Wi-Fi desactivado".encode())
                return
            datos = {clave: valores[0] for clave, valores in
                     parse_qs(cuerpo.decode("utf-8", "replace"), keep_blank_values=True).items()}
            codigo, mensaje = self.cerebro.wifi.ordenar(partes.path[len("/wifi/"):], datos)
            self.responder(codigo, "text/plain; charset=utf-8", mensaje.encode())
            return
        if partes.path != "/actualizar":
            self.responder(404, "text/plain", b"No encontrado")
            return
        args = {clave: valores[0] for clave, valores in parse_qs(partes.query, keep_blank_values=True).items()}
        error = self.cerebro.actualizar(args)
        if error:
            self.responder(409, "text/plain; charset=utf-8", error.encode())
        else:
            self.responder(200, "text/plain", b"OK")

    def log_message(self, formato, *args):
        pass  # El dashboard consulta cada 500 ms: no llenar el log


def obtenerIP():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))  # No envía nada; solo elige la interfaz de salida
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    parser = argparse.ArgumentParser(description="Cerebro del seguidor de línea (Raspberry Pi 5 + ESP32-S3)")
    parser.add_argument("--serie", default=PUERTO_SERIE, help=f"Puerto serie del ESP32 (por defecto {PUERTO_SERIE})")
    parser.add_argument("--baudios", type=int, default=BAUDIOS_ENLACE, help=f"Velocidad del enlace (por defecto {BAUDIOS_ENLACE})")
    parser.add_argument("--puerto", type=int, default=PUERTO_HTTP, help=f"Puerto del dashboard (por defecto {PUERTO_HTTP})")
    parser.add_argument("--config", default=ARCHIVO_CONFIG, help="Archivo de parámetros")
    parser.add_argument("--sin-wifi", action="store_true",
                        help="No gestionar el Wi-Fi (sin hotspot ni sección Wi-Fi en el dashboard)")
    opciones = parser.parse_args()

    cerebro = Cerebro(opciones.config)
    if not opciones.sin_wifi:
        gestor = wifi.GestorWifi(cerebro.configWifi(), cerebro.puedeCambiarRed)
        if gestor.activo:
            cerebro.wifi = gestor
            threading.Thread(target=gestor.bucle, daemon=True).start()
        else:
            print("! nmcli no encontrado: la gestión del Wi-Fi queda desactivada.")

    with open(ARCHIVO_HTML, "rb") as f:
        ManejadorHTTP.html = f.read()
    ManejadorHTTP.cerebro = cerebro

    servidor = ThreadingHTTPServer(("0.0.0.0", opciones.puerto), ManejadorHTTP)
    servidor.daemon_threads = True

    threading.Thread(target=bucleEnlace, args=(cerebro, opciones.serie, opciones.baudios), daemon=True).start()

    sufijo = "" if opciones.puerto == 80 else f":{opciones.puerto}"
    print("=============================================")
    print("  CEREBRO DEL SEGUIDOR EN MARCHA")
    print(f"  DASHBOARD: http://{obtenerIP()}{sufijo}/")
    print("=============================================")

    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
