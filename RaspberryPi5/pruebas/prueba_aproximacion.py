# Bifurcación en Y con marca: al ver la marca negra (sensor exterior) baja a la velocidad mínima, al
# encontrar la Y toma la rama del lado de la marca (izquierda si no hubo marca) sin detenerse y luego
# recupera la velocidad normal. Simulación sin hardware (sin ESP32 ni pyserial).
import sys, types, os, tempfile, json
sys.modules.setdefault("serial", types.ModuleType("serial"))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cerebro as cb

BASE = 150
FONDO, MARCA = 500, 3500          # Lectura de los exteriores sobre el fondo / sobre la marca (umbral 2000)
CENTRO, ENSANCHA, HUECO, UNA_RAMA = (0, 0, 1, 0, 0), (0, 1, 1, 1, 0), (1, 1, 0, 1, 1), (0, 0, 1, 0, 0)   # hueco fuerte

def nuevo(**params):
    c = cb.Cerebro(os.path.join(tempfile.mkdtemp(), "config.json"))
    c.esp32Detectado = True; c.ultimaTramaSensores = 0.0
    c.umbralIzq, c.umbralDer = 2000, 2000
    c.calibracionValida = True
    args = {"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL",
            "vBase": str(BASE), "vMax": "220", "balance": "0", "rectoPerdida": "0"}
    args.update(params)
    assert c.actualizar(args) is None and c.robotActivo
    return c

def ver(c, patron, desde, hasta, extI=FONDO, extD=FONDO, paso=0.01):
    t, m = desde, None
    while t < hasta - 1e-9:
        with c.lock: m = c.interpretarTrama("S,%d,%d,%d,%d,%d,%d,%d" % ((extI,) + patron + (extD,)), t)
        t += paso
    return m, hasta

def hasta_la_y(c, t, extI=FONDO, extD=FONDO):
    """Tronco + ensanchamiento + hueco de 80 ms. Devuelve (motores, t)."""
    m, t = ver(c, CENTRO, t, t + 0.3)
    m, t = ver(c, ENSANCHA, t, t + 0.05)
    return ver(c, HUECO, t, t + 0.08)

# --- Sin marca: velocidad normal ---
c = nuevo()
m, t = ver(c, CENTRO, 0.0, 1.0)
assert m == (BASE, BASE) and not c.aproximando and c.estadoBifurcacion() == "SIGUIENDO LA LÍNEA"
assert c.velocidadMinima == 90 and c.estado()["vMinima"] == 90
print("SIN MARCA OK")

# --- Marca derecha: baja a la velocidad mínima y sigue la línea ---
c = nuevo()
m, t = ver(c, CENTRO, 0.0, 0.5)
m, t = ver(c, CENTRO, t, t + 0.05, extD=MARCA)
assert c.aproximando and c.direccionProximoGiro == 1
assert m == (90, 90), m                                   # velocidad mínima, siguiendo la línea (PID en 0)
assert "APROXIMANDO" in c.estado()["bifEstado"] and "DERECHA" in c.estado()["bifEstado"]
m, t = ver(c, CENTRO, t, t + 0.5)                         # ya pasó la marca: sigue lento hasta la Y
assert c.aproximando and m == (90, 90)
print("MARCA DERECHA OK")

# --- Y con marca derecha: toma la derecha sin detenerse y luego recupera la velocidad ---
m, t = hasta_la_y(c, t)
assert c.ramaDireccion == 1 and c.conteoBifurcaciones == 1 and not c.aproximando
assert m[0] > m[1] and min(m) > 0, m                      # gira a la derecha y avanza (no se detiene)
assert "RAMA DERECHA" in c.estado()["bifEstado"] and "marca" in c.estado()["bifEstado"]
m, t = ver(c, UNA_RAMA, t, t + 0.1)
assert c.ramaDireccion == 1                               # aún no da por tomada la rama (0,25 s sin hueco)
m, t = ver(c, UNA_RAMA, t, t + 0.3)
assert c.ramaDireccion is None and m == (BASE, BASE) and c.direccionProximoGiro == -1, (c.ramaDireccion, m)
assert c.estadoBifurcacion().startswith("SIGUIENDO LA LÍNEA") and c.robotActivo
print("Y CON MARCA DERECHA OK")

# --- La máscara solo vale mientras se ven las dos ramas: sin hueco el PID usa todos los sensores ---
c = nuevo()
m, t = ver(c, CENTRO, 0.0, 0.3, extD=MARCA)
m, t = hasta_la_y(c, t)
assert c.ramaDireccion == 1
m, t = ver(c, (0, 1, 1, 0, 0), t, t + 0.05)               # sin hueco, línea hacia la izquierda: corrige hacia ella
assert c.ramaDireccion == 1 and m[0] < m[1], m
print("MÁSCARA SOLO CON HUECO OK")

# --- Circuito: la Y se abre en dos ramas paralelas que vuelven a unirse. Al unirse, la rama que no se
# tomó entra en el sensor exterior del lado contrario y NO debe confundirse con una marca nueva ---
def tomar_rama_derecha(c, t):
    m, t = ver(c, CENTRO, t, t + 0.3, extD=MARCA)          # marca derecha
    m, t = hasta_la_y(c, t)                                # la Y: toma la derecha
    m, t = ver(c, UNA_RAMA, t, t + 0.3)                    # rama tomada
    assert c.ramaDireccion is None
    return t

c = nuevo()
ver(c, CENTRO, 0.0, 0.3)
t = tomar_rama_derecha(c, 0.3)
assert c.ignorarMarcaLado == -1 and "ignora marcas de la IZQUIERDA" in c.estadoBifurcacion()
m, t = ver(c, UNA_RAMA, t, t + 1.0)                        # tramo paralelo
m, t = ver(c, UNA_RAMA, t, t + 0.4, extI=MARCA)            # unión: la otra rama pasa bajo el exterior izquierdo
assert not c.aproximando and m == (BASE, BASE), (c.aproximando, m)     # no baja la velocidad
assert c.direccionProximoGiro == -1 and c.ignorarMarcaLado == -1 and c.ignorarVista
m, t = ver(c, UNA_RAMA, t, t + 0.1)                        # la unión ya pasó
assert c.ignorarMarcaLado is None and "Unión" in c.bifEventos[-1]
m, t = ver(c, UNA_RAMA, t, t + 2.0)                        # recorrido circular hasta la Y inicial: velocidad normal
assert not c.aproximando and m == (BASE, BASE)
# Una marca izquierda de verdad antes de la siguiente Y sí vale
m, t = ver(c, UNA_RAMA, t, t + 0.1, extI=MARCA)
assert c.aproximando and c.direccionProximoGiro == -1 and m == (90, 90)
m, t = hasta_la_y(c, t)
assert c.ramaDireccion == -1                               # y toma la izquierda por la marca, no por la unión
print("CIRCUITO: UNIÓN IGNORADA OK")

# La cola de la separación (el exterior contrario aún ve la otra rama justo después de la Y) no cuenta como unión vista
c = nuevo()
ver(c, CENTRO, 0.0, 0.3)
t = tomar_rama_derecha(c, 0.3)
m, t = ver(c, UNA_RAMA, t, t + 0.2, extI=MARCA)           # cola: antes de BIF_UNION_MIN
m, t = ver(c, UNA_RAMA, t, t + 0.1)                        # y se apaga
assert c.ignorarMarcaLado == -1 and not c.ignorarVista     # sigue esperando la unión de verdad
m, t = ver(c, UNA_RAMA, t, t + 1.0)
m, t = ver(c, UNA_RAMA, t, t + 0.4, extI=MARCA)           # la unión real
assert not c.aproximando and m == (BASE, BASE)
m, t = ver(c, UNA_RAMA, t, t + 0.1)
assert c.ignorarMarcaLado is None
print("CIRCUITO: COLA DE LA SEPARACIÓN OK")

# Si el sensor sigue viendo la otra rama todo el tramo paralelo, se supera igual cuando se une
c = nuevo()
ver(c, CENTRO, 0.0, 0.3)
t = tomar_rama_derecha(c, 0.3)
m, t = ver(c, UNA_RAMA, t, t + 2.0, extI=MARCA)
assert not c.aproximando and c.ignorarVista and m == (BASE, BASE)
m, t = ver(c, UNA_RAMA, t, t + 0.1)
assert c.ignorarMarcaLado is None
print("CIRCUITO: RAMAS MUY PEGADAS OK")

# Las marcas del MISMO lado de la rama tomada sí valen, y por defecto (sin marca) a la izquierda se ignora la derecha
c = nuevo()
ver(c, CENTRO, 0.0, 0.3)
t = tomar_rama_derecha(c, 0.3)
m, t = ver(c, UNA_RAMA, t, t + 0.1, extD=MARCA)
assert c.aproximando and c.direccionProximoGiro == 1 and m == (90, 90)
c = nuevo()
m, t = hasta_la_y(c, 0.0)                                  # sin marca: izquierda por defecto
m, t = ver(c, UNA_RAMA, t, t + 0.3)
assert c.ignorarMarcaLado == 1
m, t = ver(c, UNA_RAMA, t, t + 1.0, extD=MARCA)
assert not c.aproximando and m == (BASE, BASE)
print("CIRCUITO: LADOS OK")

# Si nunca ve la unión, tras BIF_UNION_MAX vuelve a atender las marcas de ese lado
c = nuevo()
ver(c, CENTRO, 0.0, 0.3)
t = tomar_rama_derecha(c, 0.3)
m, t = ver(c, UNA_RAMA, t, t + cb.BIF_UNION_MAX + 0.5, paso=0.05)
m, t = ver(c, UNA_RAMA, t, t + 0.1, extI=MARCA)
assert c.aproximando and c.direccionProximoGiro == -1 and "No vio la unión" in " ".join(c.bifEventos)
print("CIRCUITO: SIN UNIÓN OK")

# --- bifAprox: límites, persistencia, vacíos, y el efecto de acortarlo ---
c = nuevo()
c.actualizar({"bifAprox": "1"}); assert c.bifAproxMs == 500
c.actualizar({"bifAprox": "99999"}); assert c.bifAproxMs == 15000
c.actualizar({"bifAprox": "1500"}); assert cb.Cerebro(c.archivoConfig).bifAproxMs == 1500
error = c.actualizar({"bifAprox": "", "kp": "9"})
assert error and "bifAprox" in error and c.bifAproxMs == 1500
ver(c, CENTRO, 0.0, 0.3)
m, t = ver(c, CENTRO, 0.3, 0.4, extD=MARCA)
assert c.aproximando
m, t = ver(c, CENTRO, t, t + 1.7, paso=0.05)
assert not c.aproximando and m == (BASE, BASE)             # a los 1,5 s olvida la marca
print("BIFAPROX OK")

# --- Marca izquierda: toma la izquierda ---
c = nuevo()
m, t = ver(c, CENTRO, 0.0, 0.5)
m, t = ver(c, CENTRO, t, t + 0.05, extI=MARCA)
assert c.aproximando and c.direccionProximoGiro == -1 and m == (90, 90)
m, t = hasta_la_y(c, t)
assert c.ramaDireccion == -1 and m[0] < m[1] and min(m) > 0, m
print("Y CON MARCA IZQUIERDA OK")

# --- Y sin marca: izquierda por defecto, sin bajar la velocidad antes ---
c = nuevo()
m, t = ver(c, CENTRO, 0.0, 0.3)
assert m == (BASE, BASE)
m, t = hasta_la_y(c, 0.3)
assert c.ramaDireccion == -1 and not c.ramaPorMarca and m[0] < m[1] and "por defecto" in c.estado()["bifEstado"]
print("Y SIN MARCA OK")

# --- La marca derecha después de una Y ya tomada no se arrastra a la siguiente ---
c = nuevo()
m, t = ver(c, CENTRO, 0.0, 0.3, extD=MARCA)
m, t = hasta_la_y(c, t)
m, t = ver(c, UNA_RAMA, t, t + cb.BIF_REARME + 0.2)
assert c.ramaDireccion is None and c.direccionProximoGiro == -1
m, t = hasta_la_y(c, t)                                  # otra Y sin marca: izquierda
assert c.ramaDireccion == -1 and c.conteoBifurcaciones == 2
print("SIN ARRASTRAR LA MARCA OK")

# --- Ruido de un instante o marca en los dos lados (línea que cruza): no cuenta ---
c = nuevo()
ver(c, CENTRO, 0.0, 0.5)
m, t = ver(c, CENTRO, 0.5, 0.51, extD=MARCA)             # un solo fotograma
m, t = ver(c, CENTRO, t, t + 0.3)
assert not c.aproximando and m == (BASE, BASE)
m, t = ver(c, CENTRO, t, t + 0.2, extI=MARCA, extD=MARCA)
assert not c.aproximando and m == (BASE, BASE)
print("RUIDO Y AMBIGÜEDAD OK")

# --- Marca sin Y: pasados bifAprox ms (3 s por defecto) se olvida y vuelve a la velocidad normal ---
c = nuevo()
ver(c, CENTRO, 0.0, 0.3)
m, t = ver(c, CENTRO, 0.3, 0.4, extD=MARCA)
assert c.aproximando
assert c.bifAproxMs == 3000 and c.estado()["bifAprox"] == 3000
m, t = ver(c, CENTRO, t, t + 2.5, paso=0.05)
assert c.aproximando and m == (90, 90)
m, t = ver(c, CENTRO, t, t + 1.0, paso=0.05)
assert not c.aproximando and m == (BASE, BASE) and c.direccionProximoGiro == -1
print("MARCA SIN Y OK")

# --- vMinima: nunca sube por encima de la velocidad del perfil; límites, persistencia y vacíos ---
c = nuevo(vMinima="250")
ver(c, CENTRO, 0.0, 0.3)
m, t = ver(c, CENTRO, 0.3, 0.4, extD=MARCA)
assert c.aproximando and m == (BASE, BASE), m           # 250 > 150: no acelera
c = nuevo()
c.actualizar({"vMinima": "1"}); assert c.velocidadMinima == 30
c.actualizar({"vMinima": "999"}); assert c.velocidadMinima == 255
c.actualizar({"vMinima": "75"}); assert cb.Cerebro(c.archivoConfig).velocidadMinima == 75
error = c.actualizar({"vMinima": "", "kp": "9"})
assert error and "vMinima" in error and c.velocidadMinima == 75
print("VELOCIDAD MÍNIMA OK")

# --- Botón: desactivada no detecta, no cuenta, no baja la velocidad ni gira; al activarla vuelve ---
c = nuevo()
c.actualizar({"giros": "0"})
assert not c.girosHabilitados and c.estado()["bifEstado"] == "DETECCIÓN DESACTIVADA"
m, t = ver(c, CENTRO, 0.0, 0.3)
m, t = ver(c, CENTRO, t, t + 0.1, extD=MARCA)
assert not c.aproximando and m == (BASE, BASE)
m, t = hasta_la_y(c, t)
assert c.conteoBifurcaciones == 0 and c.ramaDireccion is None
c.actualizar({"giros": "1"})
assert c.girosHabilitados
m, t = hasta_la_y(c, t + 1.0)
assert c.conteoBifurcaciones == 1 and c.ramaDireccion == -1
c.actualizar({"giros": "0"})                             # al desactivar en plena rama, la suelta
ver(c, UNA_RAMA, t, t + 0.05)
assert c.ramaDireccion is None and not c.aproximando
print("BOTÓN OK")

# --- Con el carrito parado no se aproxima ni toma ramas, pero sí cuenta la Y ---
c = nuevo(); c.actualizar({"activo": "0"})
assert not c.robotActivo
m, t = ver(c, CENTRO, 0.0, 0.3, extD=MARCA)
assert not c.aproximando
m, t = hasta_la_y(c, t)
assert c.ramaDireccion is None and c.conteoBifurcaciones == 1
print("PARADO OK")

# --- ARRANCAR olvida cualquier aproximación anterior ---
c = nuevo()
ver(c, CENTRO, 0.0, 0.3, extD=MARCA)
assert c.aproximando
c.actualizar({"activo": "0"})
c.calibracionValida = True
c.actualizar({"activo": "1", "accionRojo": "PERFIL", "accionVerde": "PERFIL", "accionAzul": "PERFIL"})
assert not c.aproximando and c.ramaDireccion is None and c.direccionProximoGiro == -1
print("ARRANCAR OK")

json.dumps(c.estado())
print("Todas las pruebas de aproximación a la bifurcación Y pasaron")
