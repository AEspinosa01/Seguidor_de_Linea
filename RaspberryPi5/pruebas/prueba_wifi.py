# Wi-Fi: redes conocidas, hotspot de configuración y bloqueo con el carrito en marcha.
# Simulación sin hardware: nmcli e iw son falsos, no hace falta NetworkManager ni pyserial.
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import wifi as wf
import cerebro as cb

CONFIG = {"wifiHotspotSsid": "Seguidor-Config", "wifiHotspotClave": "clave1234",
          "wifiEsperaInicial": 45, "wifiReintento": 120}


class NMFalso:
    """Imita las órdenes de nmcli e iw que usa GestorWifi."""

    def __init__(self, visibles=None, guardadas=None, conectadoA=None):
        self.visibles = dict(visibles or {})    # ssid -> clave correcta ("" = abierta)
        self.guardadas = dict(guardadas or {})  # nombre de conexión -> (ssid, clave)
        self.activa = conectadoA                # nombre de la conexión activa
        self.hotspot = None                     # nombre del perfil del hotspot si está arriba
        self.autoconnectHotspot = None
        self.clientes = 0
        self.llamadas = []

    def __call__(self, args, timeout):
        self.llamadas.append(list(args))
        if args[0] == "iw":
            return 0, "".join("Station aa:bb:cc:dd:ee:0%d (on wlan0)\n\tsignal: -40\n" % i for i in range(self.clientes))
        a = [x for x in args[1:] if x not in ("--wait", "30", "-t")]
        if a[:2] == ["-f", "DEVICE,TYPE,STATE,CONNECTION"]:
            con = self.hotspot or self.activa
            estado = "connected" if con else "disconnected"
            return 0, "lo:loopback:unmanaged:\nwlan0:wifi:%s:%s\n" % (estado, (con or "").replace(":", "\\:"))
        if a[:3] == ["-g", "IP4.ADDRESS", "device"]:
            return 0, ("10.42.0.1/24\n" if self.hotspot else "192.168.1.50/24\n" if self.activa else "")
        if a[:2] == ["-f", "NAME,TYPE"]:
            perfiles = list(self.guardadas) + (["Seguidor-Config"] if self.autoconnectHotspot is not None else [])
            return 0, "".join("%s:802-11-wireless\n" % n.replace(":", "\\:") for n in perfiles) + "Wired connection 1:802-3-ethernet\n"
        if a[:2] == ["-f", "SSID,SIGNAL,SECURITY"]:
            return 0, "".join("%s:70:WPA2\n" % s.replace(":", "\\:") for s in self.visibles)
        if a[:3] == ["device", "wifi", "rescan"]:
            return (10, "Error: Scanning not allowed while in AP mode") if self.hotspot else (0, "")
        if a[:3] == ["device", "wifi", "hotspot"]:
            self.activa = None
            self.hotspot = a[a.index("con-name") + 1]
            assert a[a.index("ssid") + 1] == "Seguidor-Config" and a[a.index("password") + 1] == "clave1234"
            if self.autoconnectHotspot is None:
                self.autoconnectHotspot = True
            return 0, "Device 'wlan0' successfully activated"
        if a[:2] == ["connection", "modify"]:
            assert a[a.index("connection.autoconnect") + 1] == "no"
            self.autoconnectHotspot = False
            return 0, ""
        if a[:3] == ["connection", "down", "id"]:
            if self.hotspot == a[3]:
                self.hotspot = None
            return 0, ""
        if a[:3] == ["connection", "delete", "id"]:
            self.guardadas.pop(a[3], None)
            return 0, ""
        if a[:3] == ["device", "wifi", "connect"]:
            ssid = a[3]
            clave = a[a.index("password") + 1] if "password" in a else ""
            nombre = ssid if ssid not in self.guardadas else ssid + " 1"
            self.guardadas[nombre] = (ssid, clave)  # nmcli guarda el perfil aunque falle
            if ssid in self.visibles and self.visibles[ssid] == clave:
                self.activa = nombre
                return 0, "Device 'wlan0' successfully activated"
            return 4, "Error: Connection activation failed: Secrets were required, but not provided."
        if a[:2] == ["device", "connect"]:
            for nombre, (ssid, clave) in self.guardadas.items():
                if ssid in self.visibles and self.visibles[ssid] == clave:
                    self.activa = nombre
                    return 0, "Device 'wlan0' successfully activated"
            return 4, "Error: No suitable network found."
        raise AssertionError("nmcli inesperado: %r" % (args,))


permitido = {"si": True}
def gestor(nm):
    return wf.GestorWifi(CONFIG, lambda: permitido["si"], ejecutar=nm)

# 1. Sin red conocida: a los 45 s levanta el hotspot, con autoconnect desactivado
nm = NMFalso(visibles={"Vecino": "x" * 8})
g = gestor(nm)
g.paso(0.0); assert g.estado()["modo"] == "ARRANCANDO"
g.paso(44.0); assert nm.hotspot is None
g.paso(45.0)
e = g.estado()
assert e["modo"] == "HOTSPOT" and nm.hotspot == "Seguidor-Config" and nm.autoconnectHotspot is False
assert e["ssid"] == "Seguidor-Config" and e["ip"] == "10.42.0.1"
assert [r["ssid"] for r in e["redes"]] == ["Vecino"]  # escaneo hecho antes de levantar el hotspot
json.dumps(e)

# 2. Red conocida disponible: conecta sin levantar el hotspot
nm2 = NMFalso(visibles={"Casa": "casa1234"}, guardadas={"preconfigured": ("Casa", "casa1234")}, conectadoA="preconfigured")
g2 = gestor(nm2)
g2.paso(0.0)
e2 = g2.estado()
assert e2["modo"] == "CONECTADO" and e2["ssid"] == "preconfigured" and e2["ip"] == "192.168.1.50"
assert e2["guardadas"] == ["preconfigured"]
g2.paso(100.0); assert nm2.hotspot is None

# 3a. Contraseña errónea desde el hotspot: vuelve al hotspot, borra el perfil y muestra el error
nm.visibles["Lab"] = "lab12345"
assert g.ordenar("conectar", {"ssid": "Lab", "clave": "mala1234"})[0] == 200
g.paso(50.0)
e = g.estado()
assert e["modo"] == "HOTSPOT" and nm.hotspot == "Seguidor-Config"
assert "Lab" not in nm.guardadas and e["ultimoError"] and "Lab" in e["ultimoError"]
assert not g.ocupado()

# 3b. Contraseña correcta: queda conectada y guardada
assert g.ordenar("conectar", {"ssid": "Lab", "clave": "lab12345"})[0] == 200
g.paso(55.0)
e = g.estado()
assert e["modo"] == "CONECTADO" and nm.hotspot is None and nm.activa == "Lab" and e["ultimoError"] is None
assert "Lab" in e["guardadas"]

# 4. Con el carrito en marcha: órdenes rechazadas sin tocar nmcli, y sin cambios automáticos
permitido["si"] = False
antes = len(nm.llamadas)
assert g.ordenar("conectar", {"ssid": "Lab", "clave": "lab12345"})[0] == 409
assert g.ordenar("reintentar", {})[0] == 409
assert g.ordenar("olvidar", {"ssid": "Lab"})[0] == 409
assert len(nm.llamadas) == antes
nm.activa = None                     # se cae el router en plena carrera
g.paso(60.0); g.paso(200.0)
assert nm.hotspot is None and g.estado()["modo"] == "CONECTADO"
permitido["si"] = True
g.paso(201.0)                        # carrito detenido y más de 60 s sin red: hotspot
assert g.estado()["modo"] == "HOTSPOT" and nm.hotspot == "Seguidor-Config"

# Una orden encolada antes de arrancar el carrito se cancela si ya está en marcha al ejecutarse
assert g.ordenar("reintentar", {})[0] == 200
permitido["si"] = False
g.paso(202.0)
assert g.estado()["modo"] == "HOTSPOT" and nm.hotspot == "Seguidor-Config" and not g.ocupado()
permitido["si"] = True

# 5. Reintento automático: no con clientes en el hotspot; sí sin clientes
nm.clientes = 1
g.paso(202.0 + 121)
assert nm.hotspot == "Seguidor-Config"  # hay un móvil usando el dashboard
nm.clientes = 0
g.paso(202.0 + 122)
assert g.estado()["modo"] == "CONECTADO" and nm.activa == "Lab"  # "Lab" volvió a estar a la vista

# Escanear con hotspot: rescan falla y se mantiene la lista en caché
nm.activa = None; g.paso(400.0); g.paso(461.0)
assert g.estado()["modo"] == "HOTSPOT"
assert g.ordenar("escanear", {})[0] == 200; g.paso(462.0)
assert g.estado()["modo"] == "HOTSPOT" and g.estado()["redes"]

# Olvidar: borra la red guardada; no se puede olvidar la red activa ni una desconocida
assert g.ordenar("olvidar", {"ssid": "Lab"})[0] == 200; g.paso(463.0)
assert "Lab" not in nm.guardadas and "Lab" not in g.estado()["guardadas"]
assert g.ordenar("olvidar", {"ssid": "NoExiste"})[0] == 400
assert g2.ordenar("olvidar", {"ssid": "preconfigured"})[0] == 400

# 6. Validación
assert g.ordenar("conectar", {"ssid": "", "clave": "12345678"})[0] == 400
assert g.ordenar("conectar", {"ssid": "Lab", "clave": "corta"})[0] == 400
assert g.ordenar("conectar", {"ssid": "Lab"})[0] == 200   # red abierta: sin clave
assert g.ordenar("inventada", {})[0] == 400

# 8. SSID con espacios, comillas y dos puntos llega a nmcli como un único argumento
nm3 = NMFalso(visibles={'Mi "Red": 5G': "abcdefgh"})
g3 = gestor(nm3); g3.paso(0.0); g3.paso(45.0)
assert g3.ordenar("conectar", {"ssid": 'Mi "Red": 5G', "clave": "abcdefgh"})[0] == 200
g3.paso(46.0)
assert g3.estado()["modo"] == "CONECTADO" and nm3.activa == 'Mi "Red": 5G'
assert any(x[:6] == ["nmcli", "--wait", "30", "device", "wifi", "connect"] and x[6] == 'Mi "Red": 5G' for x in nm3.llamadas)
assert [r["ssid"] for r in g3.estado()["redes"]] == ['Mi "Red": 5G']  # el ':' escapado de nmcli -t se lee bien

# 7. Sin nmcli: DESACTIVADO, sin errores
g4 = wf.GestorWifi(CONFIG, lambda: True, activo=False)
g4.paso(100.0); assert g4.estado()["modo"] == "DESACTIVADO" and not g4.ocupado()
assert g4.ordenar("reintentar", {})[0] == 503

# Integración con cerebro.py: claves en config.json, estado y arranque bloqueado durante PROBANDO
ruta = os.path.join(tempfile.mkdtemp(), "c.json")
c = cb.Cerebro(ruta)
assert c.configWifi()["wifiHotspotSsid"] == "Seguidor-Config" and len(c.configWifi()["wifiHotspotClave"]) >= 8
c.guardarParametros()
with open(ruta, encoding="utf-8") as f:
    datos = json.load(f)
datos["wifiHotspotClave"] = "otraClave99"; datos["wifiEsperaInicial"] = 5
with open(ruta, "w", encoding="utf-8") as f:
    json.dump(datos, f)
c = cb.Cerebro(ruta)
assert c.configWifi()["wifiHotspotClave"] == "otraClave99" and c.configWifi()["wifiEsperaInicial"] == 10  # mínimo 10 s
c.guardarParametros(); assert cb.Cerebro(ruta).configWifi()["wifiHotspotClave"] == "otraClave99"  # se conserva al guardar
assert c.estado()["wifi"]["modo"] == "DESACTIVADO"

class GestorOcupado:
    def ocupado(self): return True
    def estado(self): return {"modo": "PROBANDO"}
c.wifi = GestorOcupado()
c.esp32Detectado = True; c.ultimaTramaSensores = __import__("time").monotonic(); c.calibracionValida = True
c.actualizar({"colores": "0"}); c.actualizar({"activo": "1"})
assert not c.robotActivo                       # no arranca mientras la Pi cambia de red
c.wifi = None; c.actualizar({"activo": "1"}); assert c.robotActivo
e = c.estado()["wifi"]; assert e["bloqueado"] is True
c.actualizar({"activo": "0"})
print("Wi-Fi (redes conocidas y hotspot) OK")
