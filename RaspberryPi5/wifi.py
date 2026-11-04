# =====================================================================
# GESTOR WI-FI DEL SEGUIDOR: REDES CONOCIDAS + HOTSPOT DE CONFIGURACIÓN
# Usa NetworkManager (nmcli), que viene con Raspberry Pi OS Bookworm.
# Al arrancar espera a que la Pi se conecte a una red conocida; si no lo
# logra, levanta el hotspot "Seguidor-Config" desde el que el dashboard
# permite elegir otra red. Documentación: FUNCIONAMIENTO.md, sección 14.
# =====================================================================

import shutil
import subprocess
import threading
import time
from collections import deque

INTERFAZ = "wlan0"
IP_HOTSPOT = "10.42.0.1"        # IP fija que NetworkManager da a la Pi en modo compartido
ESPERA_SIN_RED = 60             # s conectado sin red (carrito detenido) antes de volver al hotspot
TIMEOUT_CONEXION = 30           # s máximos de un intento de conexión
TIMEOUT_ORDEN = 10              # s máximos del resto de órdenes de nmcli
PERIODO_PASO = 1.0              # s entre pasos del hilo Wi-Fi

ORDENES = ("conectar", "reintentar", "olvidar", "escanear")


def ejecutarOrden(args, timeout):
    """Ejecuta una orden sin shell (cada argumento va tal cual) y devuelve (código, salida)."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "Tiempo agotado"
    except OSError as e:
        return 127, str(e)


def separarTerso(linea):
    """Separa una línea de 'nmcli -t' por ':' respetando los '\\:' y '\\\\' escapados."""
    campos, actual, escapado = [], [], False
    for ch in linea:
        if escapado:
            actual.append(ch)
            escapado = False
        elif ch == "\\":
            escapado = True
        elif ch == ":":
            campos.append("".join(actual))
            actual = []
        else:
            actual.append(ch)
    campos.append("".join(actual))
    return campos


def ultimaLinea(texto):
    lineas = [l.strip() for l in texto.strip().splitlines() if l.strip()]
    return lineas[-1] if lineas else "sin detalle"


class GestorWifi:
    """Máquina de estados del Wi-Fi.

    Modos: ARRANCANDO -> CONECTADO / HOTSPOT; PROBANDO mientras se intenta una red;
    SIN_RED si ni siquiera se pudo levantar el hotspot; DESACTIVADO sin nmcli.
    Todo el trabajo lento ocurre en paso(), que llama el hilo propio (bucle()).
    Los manejadores HTTP solo encolan órdenes (ordenar()) y leen la caché (estado()).
    """

    def __init__(self, config, puedeCambiar, ejecutar=None, activo=None, interfaz=INTERFAZ):
        self.ssidHotspot = config["wifiHotspotSsid"]
        self.claveHotspot = config["wifiHotspotClave"]
        self.esperaInicial = config["wifiEsperaInicial"]
        self.periodoReintento = config["wifiReintento"]
        self.puedeCambiar = puedeCambiar   # True si el carrito está detenido (toma el lock del Cerebro)
        self.ejecutar = ejecutar or ejecutarOrden
        self.interfaz = interfaz
        if activo is None:
            activo = ejecutar is not None or shutil.which("nmcli") is not None
        self.activo = activo

        # Orden de bloqueo: el Cerebro puede llamar a ocupado()/estado() con su lock tomado;
        # este gestor nunca llama a puedeCambiar() con self.lock tomado.
        self.lock = threading.Lock()
        self.ordenes = deque()
        self.modo = "ARRANCANDO" if activo else "DESACTIVADO"
        self.inicio = None
        self.conexion = None          # Nombre de la conexión activa (o SSID del hotspot)
        self.ip = None
        self.redes = []               # Último escaneo: [{"ssid", "senal", "segura"}]
        self.guardadas = []
        self.probando = None
        self.ultimoError = None
        self.sinConexionDesde = None
        self.ultimoIntento = 0.0

    # -----------------------------------------------------------------
    # Interfaz para cerebro.py
    # -----------------------------------------------------------------

    def estado(self):
        with self.lock:
            return {
                "modo": self.modo,
                "ssid": self.conexion,
                "ip": self.ip,
                "redes": [dict(r) for r in self.redes],
                "guardadas": list(self.guardadas),
                "probando": self.probando,
                "ultimoError": self.ultimoError,
            }

    def ocupado(self):
        """True mientras se cambia de red: el carrito no debe arrancar."""
        with self.lock:
            return self.modo == "PROBANDO"

    def ordenar(self, orden, datos):
        """Valida y encola una orden del dashboard. Devuelve (código HTTP, mensaje)."""
        if not self.activo:
            return 503, "Wi-Fi no disponible (sin NetworkManager)"
        if orden not in ORDENES:
            return 400, "Orden desconocida"
        ssid = (datos.get("ssid") or "").strip()
        clave = datos.get("clave") or ""
        if orden == "conectar":
            if not ssid or len(ssid.encode()) > 32:
                return 400, "Falta el nombre de la red (máximo 32 caracteres)"
            if clave and not 8 <= len(clave) <= 63:
                return 400, "La contraseña WPA2 debe tener entre 8 y 63 caracteres"
        if not self.puedeCambiar():
            return 409, "Detén el carrito para cambiar de red"
        if orden == "olvidar":
            with self.lock:
                if ssid not in self.guardadas:
                    return 400, "Esa red no está guardada"
                if ssid == self.conexion and self.modo == "CONECTADO":
                    return 400, "No se puede olvidar la red a la que está conectada"
        with self.lock:
            self.ordenes.append((orden, ssid, clave))
        return 200, "En cola"

    def bucle(self):
        while True:
            try:
                self.paso(time.monotonic())
            except Exception as e:  # El hilo Wi-Fi nunca debe tumbar el cerebro
                print(f"! Wi-Fi: error inesperado: {e}")
            time.sleep(PERIODO_PASO)

    # -----------------------------------------------------------------
    # Máquina de estados
    # -----------------------------------------------------------------

    def paso(self, ahora):
        if not self.activo:
            return
        if self.inicio is None:
            self.inicio = ahora
            self.leerGuardadas()
        with self.lock:
            orden = self.ordenes.popleft() if self.ordenes else None
            modo = self.modo

        if orden is not None:
            tipo, ssid, clave = orden
            if tipo == "conectar":
                self.probar(ahora, ssid, clave)
            elif tipo == "reintentar":
                self.probar(ahora)
            elif tipo == "olvidar":
                self.olvidar(ssid)
            elif tipo == "escanear":
                self.escanear(rescan=True)
            return

        if modo == "ARRANCANDO":
            if self.consultarConexion():
                self.marcarConectado()
            elif ahora - self.inicio >= self.esperaInicial and self.puedeCambiar():
                print("-> Wi-Fi: ninguna red conocida; levantando el hotspot")
                self.levantarHotspot(ahora)
        elif modo == "CONECTADO":
            if self.consultarConexion():
                self.sinConexionDesde = None
                if self.ip is None:
                    self.marcarConectado()
            elif self.sinConexionDesde is None:
                self.sinConexionDesde = ahora
            elif ahora - self.sinConexionDesde >= ESPERA_SIN_RED and self.puedeCambiar():
                print("-> Wi-Fi: red perdida; levantando el hotspot")
                self.levantarHotspot(ahora)
        elif modo in ("HOTSPOT", "SIN_RED"):
            if (ahora - self.ultimoIntento >= self.periodoReintento and self.puedeCambiar()
                    and (modo == "SIN_RED" or self.clientesHotspot() == 0)):
                self.probar(ahora)

    def probar(self, ahora, ssid=None, clave=""):
        """Intenta una red concreta (ssid) o las redes conocidas (ssid=None).

        Primero marca PROBANDO y después comprueba que el carrito sigue detenido:
        así el Cerebro, que rechaza ARRANCAR durante PROBANDO, nunca arranca a mitad.
        """
        with self.lock:
            modoAnterior = self.modo
            self.modo = "PROBANDO"
            self.probando = ssid or "redes conocidas"
        if not self.puedeCambiar():
            with self.lock:
                self.modo = modoAnterior
                self.probando = None
                self.ultimoError = "Cambio de red cancelado: el carrito está en marcha"
            return
        self.ultimoIntento = ahora

        if modoAnterior in ("HOTSPOT", "SIN_RED"):
            self.nmcli(["connection", "down", "id", self.ssidHotspot])

        error = None
        if ssid is not None:
            antes = set(self.leerGuardadas())
            args = ["--wait", str(TIMEOUT_CONEXION), "device", "wifi", "connect", ssid]
            if clave:
                args += ["password", clave]
            args += ["ifname", self.interfaz]
            codigo, salida = self.nmcli(args, TIMEOUT_CONEXION + 10)
            if codigo == 0 and self.consultarConexion():
                print(f"-> Wi-Fi: conectada a {ssid}")
                self.marcarConectado()
                return
            # Una contraseña errónea no debe quedar guardada
            for nombre in set(self.leerGuardadas()) - antes:
                self.nmcli(["connection", "delete", "id", nombre])
            error = f"No se pudo conectar a {ssid}: {ultimaLinea(salida)}"

        # Redes conocidas (también como vuelta atrás si falló la red pedida)
        codigo, salida = self.nmcli(["--wait", str(TIMEOUT_CONEXION), "device", "connect", self.interfaz],
                                    TIMEOUT_CONEXION + 10)
        if codigo == 0 and self.consultarConexion():
            print("-> Wi-Fi: conectada a una red conocida")
            self.marcarConectado(error)
            return
        if error is None and ssid is None and modoAnterior not in ("HOTSPOT", "SIN_RED"):
            error = "Ninguna red conocida a la vista"
        print(f"-> Wi-Fi: {error or 'ninguna red conocida a la vista'}; vuelve el hotspot")
        self.levantarHotspot(ahora, error)

    def levantarHotspot(self, ahora, error=None):
        self.escanear(rescan=True)   # Con el hotspot arriba la radio puede no poder escanear
        codigo, salida = self.nmcli(["device", "wifi", "hotspot", "ifname", self.interfaz,
                                     "con-name", self.ssidHotspot, "ssid", self.ssidHotspot,
                                     "password", self.claveHotspot])
        self.ultimoIntento = ahora
        self.sinConexionDesde = None
        if codigo != 0:
            print(f"! Wi-Fi: no se pudo levantar el hotspot: {ultimaLinea(salida)}")
            with self.lock:
                self.modo = "SIN_RED"
                self.conexion = None
                self.ip = None
                self.probando = None
                self.ultimoError = error or f"No se pudo crear el hotspot: {ultimaLinea(salida)}"
            return
        # NetworkManager nunca debe preferir el hotspot a una red real
        self.nmcli(["connection", "modify", self.ssidHotspot, "connection.autoconnect", "no"])
        self.leerGuardadas()
        with self.lock:
            self.modo = "HOTSPOT"
            self.conexion = self.ssidHotspot
            self.ip = IP_HOTSPOT
            self.probando = None
            self.ultimoError = error

    def marcarConectado(self, error=None):
        codigo, salida = self.nmcli(["-g", "IP4.ADDRESS", "device", "show", self.interfaz])
        ip = salida.strip().split("|")[0].split("/")[0].strip() if codigo == 0 else ""
        self.leerGuardadas()
        self.sinConexionDesde = None
        with self.lock:
            self.modo = "CONECTADO"
            self.ip = ip or None
            self.probando = None
            self.ultimoError = error

    def olvidar(self, nombre):
        codigo, salida = self.nmcli(["connection", "delete", "id", nombre])
        self.leerGuardadas()
        if codigo != 0:
            with self.lock:
                self.ultimoError = f"No se pudo olvidar {nombre}: {ultimaLinea(salida)}"

    # -----------------------------------------------------------------
    # Consultas a NetworkManager
    # -----------------------------------------------------------------

    def nmcli(self, args, timeout=TIMEOUT_ORDEN):
        return self.ejecutar(["nmcli"] + args, timeout)

    def consultarConexion(self):
        """True si la interfaz está conectada a una red real (no al hotspot)."""
        codigo, salida = self.nmcli(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"])
        if codigo != 0:
            return False
        for linea in salida.splitlines():
            campos = separarTerso(linea)
            if len(campos) >= 4 and campos[0] == self.interfaz:
                conectada = campos[2] == "connected" and campos[3] not in ("", self.ssidHotspot)
                if conectada:
                    with self.lock:
                        self.conexion = campos[3]
                return conectada
        return False

    def leerGuardadas(self):
        codigo, salida = self.nmcli(["-t", "-f", "NAME,TYPE", "connection", "show"])
        nombres = []
        if codigo == 0:
            for linea in salida.splitlines():
                campos = separarTerso(linea)
                if len(campos) >= 2 and campos[1] == "802-11-wireless" and campos[0] != self.ssidHotspot:
                    nombres.append(campos[0])
        with self.lock:
            self.guardadas = nombres
        return nombres

    def escanear(self, rescan):
        if rescan:
            codigo, _ = self.nmcli(["device", "wifi", "rescan", "ifname", self.interfaz])
            if codigo != 0:
                return  # Con el hotspot arriba suele fallar: se queda la lista anterior
        codigo, salida = self.nmcli(["-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                                     "ifname", self.interfaz, "--rescan", "no"])
        if codigo != 0:
            return
        redes = {}
        for linea in salida.splitlines():
            campos = separarTerso(linea)
            if len(campos) < 3 or not campos[0] or campos[0] == self.ssidHotspot:
                continue  # Redes ocultas (sin SSID) y el propio hotspot
            try:
                senal = int(campos[1])
            except ValueError:
                senal = 0
            seguridad = campos[2].strip()
            red = {"ssid": campos[0], "senal": senal, "segura": seguridad not in ("", "--")}
            if campos[0] not in redes or senal > redes[campos[0]]["senal"]:
                redes[campos[0]] = red
        with self.lock:
            self.redes = sorted(redes.values(), key=lambda r: -r["senal"])

    def clientesHotspot(self):
        codigo, salida = self.ejecutar(["iw", "dev", self.interfaz, "station", "dump"], TIMEOUT_ORDEN)
        if codigo != 0:
            return 1  # Ante la duda se asume que hay un móvil conectado: no echarlo
        return sum(1 for linea in salida.splitlines() if linea.startswith("Station "))
