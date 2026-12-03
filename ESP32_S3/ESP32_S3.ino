// =====================================================================
// CONTROL PID + DETECTOR DE REINICIOS + DASHBOARD + TRIM DE MOTORES
// Placa: ESP32-S3 DevKit | Driver: MX1508 / MX1616
// =====================================================================

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>
#include <Wire.h>
#include <Adafruit_TCS34725.h>
#include "esp_system.h" 

// --- CREDENCIALES WI-FI ---
// Van en credenciales.h (junto a este archivo), que NO se sube a Git. Copia credenciales.h.ejemplo
// como credenciales.h y pon tu red. Sin ese archivo compila, pero no se conecta a ninguna red.
#if __has_include("credenciales.h")
#include "credenciales.h"
#else
#define WIFI_SSID_CFG "TU_RED"
#define WIFI_PASS_CFG "TU_CLAVE"
#endif
const char* WIFI_SSID = WIFI_SSID_CFG;
const char* WIFI_PASS = WIFI_PASS_CFG;

WebServer server(80);
Preferences preferences;

#ifndef PIN_RGB_BUILTIN
#define PIN_RGB_BUILTIN 38
#endif

// --- CONFIGURACIÓN DE PINES I2C Y TCS34725 ---
#define PIN_SDA       11
#define PIN_SCL       12
#define PIN_TCS_LED   13 
#define PIN_TCS_INT   14  

Adafruit_TCS34725 tcs = Adafruit_TCS34725(TCS34725_INTEGRATIONTIME_24MS, TCS34725_GAIN_4X);
bool tcsConectado = false;
uint16_t rgbR = 0, rgbG = 0, rgbB = 0, rgbC = 0;
String colorDetectado = "NINGUNO";

// --- MAPEO DE PINES SENSORES IR ---
#define SENSOR_ANALOG_EXT_IZQ 1 
#define SENSOR_ANALOG_EXT_DER 2 

#define SENSOR_IR_LAT_IZQ   8   
#define SENSOR_IR_CENT_IZQ 18  
#define SENSOR_IR_CENTRO   17  
#define SENSOR_IR_CENT_DER 16  
#define SENSOR_IR_LAT_DER  15  

// --- MAPEO DE PINES MOTORES ---
#define IN1_MOTOR_IZQ     4   
#define IN2_MOTOR_IZQ     5   
#define IN3_MOTOR_DER     6   
#define IN4_MOTOR_DER     7   

int frecuenciaPWM = 16000;  
const int RESOLUCION_PWM  = 8;    

// --- VARIABLES DE CONTROL E ILUMINACIÓN ---
bool robotActivo = false;       
int velocidadBase = 170;        
int velocidadMax  = 200;
int balanceMotores = 0; // Compensación L/R (-100 a 100)

float Kp = 0;   
float Ki = 0;    
float Kd = 0;   

int brilloNeoPixel = 255; 
int brilloLED_TCS  = 1; 

// --- VARIABLES DE GIRO Y MEMORIA ---
bool girosHabilitados = false; 
int umbralGiro = 2000;          
int direccionProximoGiro = -1; 

int error = 0;
int ultimoError = 0;
float integral = 0;
float derivativa = 0;
float correccionPID = 0;

int lecturasIR[7] = {0, 0, 0, 0, 0, 0, 0};

unsigned long ultimoTiempoPID = 0;
const unsigned long INTERVALO_PID = 10; 

unsigned long ultimoTiempoRGB = 0;
const unsigned long INTERVALO_RGB = 100; 

String causaReinicioStr = "";

// Prototipos
String obtenerCausaReinicio();
void leerSensoresDigitales(int &latIzq, int &cIzq, int &centro, int &cDer, int &latDer);
int calcularError(int latIzq, int cIzq, int centro, int cDer, int latDer);
void moverMotores(int pwmIzq, int pwmDer);
void ejecutarGiro(int direccion);
void cargarParametrosNVS();
void guardarParametrosNVS();
void actualizarLEDEstado();
String identificarColor(uint16_t r, uint16_t g, uint16_t b, uint16_t c);
void manejarRoot();
void manejarEstado();
void manejarActualizar();

// --- DASHBOARD HTML ---
const char HTML_DASHBOARD[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Panel ESP32-S3 Seguidor de Línea</title>
  <style>
    body { font-family: Arial, sans-serif; background: #121212; color: #fff; text-align: center; margin: 0; padding: 20px; }
    h1 { color: #00e676; margin-bottom: 5px; }
    .card { background: #1e1e1e; padding: 15px; border-radius: 10px; margin: 15px auto; max-width: 500px; box-shadow: 0 4px 10px rgba(0,0,0,0.5); }
    .ir-container { display: flex; justify-content: center; gap: 6px; margin: 15px 0; }
    .ir-box { width: 60px; height: 60px; border-radius: 8px; display: flex; flex-direction: column; align-items: center; justify-content: center; font-weight: bold; background: #333; transition: 0.2s; }
    .ir-active { background: #00e676; color: #000; box-shadow: 0 0 12px #00e676; }
    .ir-analog { border: 2px solid #29b6f6; }
    .ir-label { font-size: 9px; opacity: 0.9; margin-bottom: 2px;}
    .color-preview { width: 100%; height: 45px; border-radius: 6px; margin-top: 10px; border: 1px solid #444; background: #000; transition: background 0.3s ease, color 0.3s ease; display:flex; align-items:center; justify-content:center; font-weight:bold; font-size: 16px; text-shadow: 0 0 6px #000; letter-spacing: 1px; }
    .rgb-raw-container { display: flex; justify-content: space-around; font-size: 11px; color: #aaa; margin-top: 8px; background: #141414; padding: 6px; border-radius: 4px; border: 1px solid #2a2a2a; }
    .btn { width: 45%; padding: 12px; font-size: 16px; font-weight: bold; border: none; border-radius: 6px; cursor: pointer; margin: 5px; }
    .btn-start { background: #00c853; color: white; }
    .btn-stop { background: #d50000; color: white; }
    .btn-save { background: #29b6f6; color: black; width: 95%; margin-top: 10px; }
    .btn-toggle { background: #ff9800; color: white; width: 100%; margin-top: 5px; }
    .input-group { display: flex; justify-content: space-between; align-items: center; margin: 10px 0; }
    input[type="number"] { width: 85px; padding: 6px; border-radius: 4px; border: 1px solid #444; background: #2a2a2a; color: #fff; text-align: center; }
    .status { font-weight: bold; padding: 6px 12px; border-radius: 20px; display: inline-block; margin-bottom: 10px; }
    .status-on { background: rgba(0,200,83,0.2); color: #00e676; }
    .status-off { background: rgba(213,0,0,0.2); color: #ff5252; }
    .status-giro { background: #3949ab; color: white; font-size: 14px; width: 80%; }
    .banner-reset { background: #d50000; color: white; padding: 12px; border-radius: 8px; font-weight: bold; margin-bottom: 15px; display: none; box-shadow: 0 0 15px #d50000; animation: blink 1s infinite; }
    .banner-info { background: #263238; color: #80deea; padding: 10px; border-radius: 8px; font-size: 13px; margin-bottom: 15px; border: 1px solid #00838f; }
    @keyframes blink { 50% { opacity: 0.6; } }
    hr { border: 1px solid #333; margin: 15px 0; }
  </style>
</head>
<body>
  <h1>Seguidor de Línea PID</h1>
  <p style="color: #aaa; margin-top:0;">ESP32-S3 Dashboard</p>

  <div id="bannerReset" class="banner-reset">
    ⚠️ ¡REINICIO DETECTADO EN EL ESP32!<br>
    <span id="txtCausaReset" style="font-size: 12px; font-weight: normal;"></span>
  </div>

  <div class="banner-info">
    Último Inicio: <strong id="infoCausa">Cargando...</strong> | Uptime: <strong id="infoUptime">0</strong>s
  </div>

  <div class="card">
    <div id="statusBadge" class="status status-off">ESTADO: DETENIDO</div>
    <div id="badgeGiro" class="status status-giro">PRÓXIMO GIRO: IZQUIERDA (DEFAULT)</div>
    <div>
      <button class="btn btn-start" onclick="toggleRobot(true)">INICIAR</button>
      <button class="btn btn-stop" onclick="toggleRobot(false)">PARAR</button>
    </div>
  </div>

  <!-- SENSOR TCS34725 EN VIVO -->
  <div class="card">
    <h3 style="margin-top:0; color: #ab47bc;">Sensor de Color RGB (TCS34725)</h3>
    <div id="colorPreview" class="color-preview">DETECTANDO...</div>
    <div class="rgb-raw-container">
      <span>R: <strong id="valR" style="color:#ff5252;">0</strong></span>
      <span>G: <strong id="valG" style="color:#69f0ae;">0</strong></span>
      <span>B: <strong id="valB" style="color:#40c4ff;">0</strong></span>
      <span>CLEAR: <strong id="valC" style="color:#ffd740;">0</strong></span>
    </div>
  </div>

  <div class="card">
    <h3>Sensores en Vivo (Array 7)</h3>
    <div class="ir-container">
      <div id="ir0" class="ir-box ir-analog"><span class="ir-label">MEM. IZQ(1)</span><span id="v0">0</span></div>
      <div id="ir1" class="ir-box"><span class="ir-label">L. IZQ (8)</span><span id="v1">0</span></div>
      <div id="ir2" class="ir-box"><span class="ir-label">C. IZQ (18)</span><span id="v2">0</span></div>
      <div id="ir3" class="ir-box"><span class="ir-label">CENTRO(17)</span><span id="v3">0</span></div>
      <div id="ir4" class="ir-box"><span class="ir-label">C. DER (16)</span><span id="v4">0</span></div>
      <div id="ir5" class="ir-box"><span class="ir-label">L. DER (15)</span><span id="v5">0</span></div>
      <div id="ir6" class="ir-box ir-analog"><span class="ir-label">MEM. DER(2)</span><span id="v6">0</span></div>
    </div>
    
    <div style="background: #2a2a2a; padding: 10px; border-radius: 6px; margin-top: 10px;">
      <h4 style="margin: 0 0 10px 0; color: #29b6f6;">Configuración de Memoria</h4>
      <div class="input-group"><label>Umbral Negro (Aprox 2000):</label><input type="number" id="umbral" min="0" max="4095"></div>
      <button id="btnGiros" class="btn btn-toggle" onclick="toggleGiros()">BIFURCACIONES: DESACTIVADAS</button>
    </div>
  </div>

  <div class="card">
    <h3>Ajustes PID y Rendimiento</h3>
    <div class="input-group"><label>Kp (Proporcional):</label><input type="number" id="kp" step="0.1"></div>
    <div class="input-group"><label>Ki (Integral):</label><input type="number" id="ki" step="0.1"></div>
    <div class="input-group"><label>Kd (Derivativo):</label><input type="number" id="kd" step="0.1"></div>
    <hr>
    <div class="input-group"><label>Velocidad Base:</label><input type="number" id="vBase" min="0" max="255"></div>
    <div class="input-group"><label>Velocidad Máx:</label><input type="number" id="vMax" min="0" max="255"></div>
    <div class="input-group" style="background: #333; padding: 5px; border-radius: 4px;">
      <label style="color:#00e676; font-weight:bold;">Trim Balance L/R (-100 a 100):</label>
      <input type="number" id="balance" min="-100" max="100">
    </div>
    <div class="input-group"><label>Frecuencia PWM (Hz):</label><input type="number" id="fPwm" min="100" max="40000"></div>
    <hr>
    <div class="input-group"><label>Brillo NeoPixel (0-255):</label><input type="number" id="bNeo" min="0" max="255"></div>
    <div class="input-group"><label>Brillo TCS LED (0-255):</label><input type="number" id="bTCS" min="0" max="255"></div>
    <button class="btn btn-save" onclick="guardarParametros()">Guardar Ajustes en Flash</button>
  </div>

  <script>
    let cargadoInicial = false;
    let estadoGiros = false;
    let ultimoUptime = -1;

    function actualizar() {
      fetch('/estado')
        .then(res => res.json())
        .then(data => {
          if (ultimoUptime !== -1 && data.uptime < ultimoUptime) {
              let banner = document.getElementById('bannerReset');
              document.getElementById('txtCausaReset').innerText = "Causa detectada por hardware: " + data.causaRst;
              banner.style.display = "block";
          }
          ultimoUptime = data.uptime;

          document.getElementById('infoCausa').innerText = data.causaRst;
          document.getElementById('infoUptime').innerText = data.uptime;

          // ---ACTUALIZACIÓN SENSOR COLOR TCS34725---
          let colorBox = document.getElementById('colorPreview');
          colorBox.innerText = data.color;

          document.getElementById('valR').innerText = data.rgb.r;
          document.getElementById('valG').innerText = data.rgb.g;
          document.getElementById('valB').innerText = data.rgb.b;
          document.getElementById('valC').innerText = data.rgb.c;

          // Normalización RGB dinámica para el fondo CSS
          if (data.rgb.c > 50) {
            let rNorm = Math.min(255, Math.round((data.rgb.r / data.rgb.c) * 255 * 1.5));
            let gNorm = Math.min(255, Math.round((data.rgb.g / data.rgb.c) * 255 * 1.5));
            let bNorm = Math.min(255, Math.round((data.rgb.b / data.rgb.c) * 255 * 1.5));
            colorBox.style.background = `rgb(${rNorm}, ${gNorm}, ${bNorm})`;
          } else {
            colorBox.style.background = "#000000";
          }

          // Ajuste de legibilidad según tono detectado
          if (data.color === "ROJO" || data.color === "VERDE" || data.color === "AZUL") {
            colorBox.style.color = "#ffffff";
          } else if (data.color === "BLANCO / OTRO") {
            colorBox.style.color = "#000000";
            colorBox.style.textShadow = "none";
          } else {
            colorBox.style.color = "#aaaaaa";
            colorBox.style.textShadow = "0 0 4px #000";
          }

          // ---SENSORES IR ARRAY 7---
          for (let i = 0; i < 7; i++) {
            let box = document.getElementById('ir' + i);
            let val = document.getElementById('v' + i);
            val.innerText = data.ir[i];
            
            if (i === 0 || i === 6) {
                if (data.ir[i] < data.umbral) box.classList.add('ir-active');
                else box.classList.remove('ir-active');
            } else {
                if (data.ir[i] === 1) box.classList.add('ir-active');
                else box.classList.remove('ir-active');
            }
          }

          let badgeGiro = document.getElementById('badgeGiro');
          if (data.proxGiro === -1) {
              badgeGiro.innerText = "PRÓXIMO GIRO: IZQUIERDA (DEFAULT)";
              badgeGiro.style.background = "#3949ab";
          } else {
              badgeGiro.innerText = "PRÓXIMO GIRO: DERECHA";
              badgeGiro.style.background = "#8e24aa";
          }

          let badge = document.getElementById('statusBadge');
          if (data.activo) {
            badge.innerText = "ESTADO: CORRIENDO";
            badge.className = "status status-on";
          } else {
            badge.innerText = "ESTADO: DETENIDO";
            badge.className = "status status-off";
          }

          let btnG = document.getElementById('btnGiros');
          estadoGiros = data.giros;
          if(estadoGiros) {
              btnG.innerText = "BIFURCACIONES: ACTIVADAS";
              btnG.style.background = "#00c853";
          } else {
              btnG.innerText = "BIFURCACIONES: DESACTIVADAS";
              btnG.style.background = "#ff9800";
          }

          if (!cargadoInicial) {
            document.getElementById('kp').value = data.kp;
            document.getElementById('ki').value = data.ki;
            document.getElementById('kd').value = data.kd;
            document.getElementById('vBase').value = data.vBase;
            document.getElementById('vMax').value = data.vMax;
            document.getElementById('balance').value = data.balance;
            document.getElementById('fPwm').value = data.fPwm;
            document.getElementById('umbral').value = data.umbral;
            document.getElementById('bNeo').value = data.bNeo;
            document.getElementById('bTCS').value = data.bTCS;
            cargadoInicial = true;
          }
        })
        .catch(err => { console.log("Perdiendo conexión con el ESP32..."); });
    }

    function toggleRobot(estado) {
      fetch(`/actualizar?activo=${estado ? 1 : 0}`, { method: 'POST' }).then(() => actualizar());
    }
    
    function toggleGiros() {
      fetch(`/actualizar?giros=${!estadoGiros ? 1 : 0}`, { method: 'POST' }).then(() => actualizar());
    }

    function guardarParametros() {
      let kp = document.getElementById('kp').value;
      let ki = document.getElementById('ki').value;
      let kd = document.getElementById('kd').value;
      let vBase = document.getElementById('vBase').value;
      let vMax = document.getElementById('vMax').value;
      let balance = document.getElementById('balance').value;
      let fPwm = document.getElementById('fPwm').value;
      let umbral = document.getElementById('umbral').value;
      let bNeo = document.getElementById('bNeo').value;
      let bTCS = document.getElementById('bTCS').value;

      fetch(`/actualizar?kp=${kp}&ki=${ki}&kd=${kd}&vBase=${vBase}&vMax=${vMax}&balance=${balance}&fPwm=${fPwm}&umbral=${umbral}&bNeo=${bNeo}&bTCS=${bTCS}`, { method: 'POST' })
        .then(() => alert('Parámetros guardados permanentemente en la memoria NVS'));
    }

    setInterval(actualizar, 500);
  </script>
</body>
</html>
)rawliteral";

void setup() {
  Serial.begin(115200);

  causaReinicioStr = obtenerCausaReinicio();
  Serial.print("-> Causa del último reinicio: ");
  Serial.println(causaReinicioStr);

  cargarParametrosNVS();

  neopixelWrite(PIN_RGB_BUILTIN, (brilloNeoPixel * 64) / 255, (brilloNeoPixel * 25) / 255, 0);

  pinMode(PIN_TCS_LED, OUTPUT);
  analogWriteFrequency(PIN_TCS_LED, frecuenciaPWM); 
  analogWriteResolution(PIN_TCS_LED, RESOLUCION_PWM);
  analogWrite(PIN_TCS_LED, brilloLED_TCS);

  Wire.begin(PIN_SDA, PIN_SCL);
  if (tcs.begin()) {
    Serial.println("-> Sensor TCS34725 detectado.");
    tcsConectado = true;
  } else {
    Serial.println("! ADVERTENCIA: TCS34725 no encontrado en bus I2C.");
  }

  pinMode(SENSOR_ANALOG_EXT_IZQ, INPUT);
  pinMode(SENSOR_ANALOG_EXT_DER, INPUT);

  pinMode(SENSOR_IR_LAT_IZQ, INPUT);
  pinMode(SENSOR_IR_CENT_IZQ, INPUT);
  pinMode(SENSOR_IR_CENTRO, INPUT);
  pinMode(SENSOR_IR_CENT_DER, INPUT);
  pinMode(SENSOR_IR_LAT_DER, INPUT);
  
  pinMode(PIN_TCS_INT, INPUT_PULLUP); 

  const uint8_t pinesMotores[] = {IN1_MOTOR_IZQ, IN2_MOTOR_IZQ, IN3_MOTOR_DER, IN4_MOTOR_DER};
  for (uint8_t pin : pinesMotores) {
    pinMode(pin, OUTPUT);
    analogWriteFrequency(pin, frecuenciaPWM);
    analogWriteResolution(pin, RESOLUCION_PWM);
    analogWrite(pin, 0);
  }

  moverMotores(0, 0);

  Serial.println("\nConectando a Wi-Fi...");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  WiFi.setSleep(false); // Sin modem-sleep: menor latencia del dashboard

  Serial.println("\n=============================================");
  Serial.println("  CONEXIÓN WI-FI ESTABLECIDA!");
  Serial.print  ("  DIRECCIÓN IP: http://");
  Serial.println(WiFi.localIP());
  Serial.println("=============================================");

  actualizarLEDEstado();

  server.on("/", HTTP_GET, manejarRoot);
  server.on("/estado", HTTP_GET, manejarEstado);
  server.on("/actualizar", HTTP_POST, manejarActualizar);

  server.begin();
}

void loop() {
  server.handleClient();

  unsigned long ahora = millis();

  if (tcsConectado && (ahora - ultimoTiempoRGB >= INTERVALO_RGB)) {
    ultimoTiempoRGB = ahora;
    // Lectura directa de registros: getRawData() bloquea ~25 ms (tiempo de integración)
    rgbC = tcs.read16(TCS34725_CDATAL);
    rgbR = tcs.read16(TCS34725_RDATAL);
    rgbG = tcs.read16(TCS34725_GDATAL);
    rgbB = tcs.read16(TCS34725_BDATAL);
    colorDetectado = identificarColor(rgbR, rgbG, rgbB, rgbC);
  }

  if (ahora - ultimoTiempoPID >= INTERVALO_PID) {
    ultimoTiempoPID = ahora;

    int extIzq = analogRead(SENSOR_ANALOG_EXT_IZQ);
    int extDer = analogRead(SENSOR_ANALOG_EXT_DER);

    int irLatIzq, irCentIzq, irCentro, irCentDer, irLatDer;
    leerSensoresDigitales(irLatIzq, irCentIzq, irCentro, irCentDer, irLatDer);

    lecturasIR[0] = extIzq;
    lecturasIR[1] = irLatIzq;
    lecturasIR[2] = irCentIzq;
    lecturasIR[3] = irCentro;
    lecturasIR[4] = irCentDer;
    lecturasIR[5] = irLatDer;
    lecturasIR[6] = extDer;

    if (robotActivo) {
        if (extIzq < umbralGiro) {
            direccionProximoGiro = -1; 
        }
        if (extDer < umbralGiro) {
            direccionProximoGiro = 1;  
        }

        bool interseccionDetectada = (irLatIzq == 1 && irLatDer == 1);

        if (girosHabilitados && interseccionDetectada) {
            ejecutarGiro(direccionProximoGiro); 
            direccionProximoGiro = -1; 
        } else {
            error = calcularError(irLatIzq, irCentIzq, irCentro, irCentDer, irLatDer);

            integral += error;
            integral = constrain(integral, -50, 50);
            derivativa = error - ultimoError;

            correccionPID = (Kp * error) + (Ki * integral) + (Kd * derivativa);
            ultimoError = error;

            int baseIzq = velocidadBase + balanceMotores;
            int baseDer = velocidadBase - balanceMotores;

            int velIzq = baseIzq + correccionPID;
            int velDer = baseDer - correccionPID;

            moverMotores(velIzq, velDer);
        }
    } else {
      moverMotores(0, 0);
    }
  }
}

// =====================================================================
// FUNCIONES DE DIAGNÓSTICO DE SISTEMA
// =====================================================================

String obtenerCausaReinicio() {
    esp_reset_reason_t reason = esp_reset_reason();
    switch (reason) {
        case ESP_RST_POWERON:   return "POWER_ON (Encendido por botón/cable)";
        case ESP_RST_EXT:       return "RESET_EXTERNO (Botón EN/Reset presionado)";
        case ESP_RST_SW:        return "RESET_SOFTWARE (Reinicio por código)";
        case ESP_RST_PANIC:     return "CRASH / PANIC (Error grave en código C++)";
        case ESP_RST_INT_WDT:   return "WATCHDOG_INT (Bucle infinito en procesador)";
        case ESP_RST_TASK_WDT:  return "WATCHDOG_TASK (Tarea bloqueada)";
        case ESP_RST_BROWNOUT:  return "BROWNOUT (Caída de voltaje/Pico de corriente)";
        default:                return "DESCONOCIDO (" + String(reason) + ")";
    }
}

// =====================================================================
// FUNCIONES DE CONTROL Y MOVIMIENTO
// =====================================================================

void ejecutarGiro(int direccion) {
    moverMotores(0, 0);
    delay(100);

    moverMotores(velocidadBase, velocidadBase);
    delay(150); 

    if (direccion == -1) {
        moverMotores(-velocidadBase, velocidadBase); 
    } else {
        moverMotores(velocidadBase, -velocidadBase); 
    }
    
    delay(250); 

    unsigned long inicioGiro = millis();
    while (millis() - inicioGiro < 2000) { 
        int centro = !digitalRead(SENSOR_IR_CENTRO);
        if (centro == 1) {
            break; 
        }
        delay(5);
    }

    moverMotores(0, 0);
    ultimoError = 0;
    integral = 0;
}

void leerSensoresDigitales(int &latIzq, int &cIzq, int &centro, int &cDer, int &latDer) {
  latIzq = !digitalRead(SENSOR_IR_LAT_IZQ);  
  cIzq   = !digitalRead(SENSOR_IR_CENT_IZQ); 
  centro = !digitalRead(SENSOR_IR_CENTRO);   
  cDer   = !digitalRead(SENSOR_IR_CENT_DER); 
  latDer = !digitalRead(SENSOR_IR_LAT_DER);  
}

// Promedio ponderado: da -4..4 igual que la tabla de patrones original,
// pero también cubre patrones que antes caían en 0 (ej. 1 1 1 0 0 -> -2)
int calcularError(int latIzq, int cIzq, int centro, int cDer, int latDer) {
  int activos = latIzq + cIzq + centro + cDer + latDer;
  if (activos == 0) return ultimoError; // Línea perdida

  int suma = (-4 * latIzq) + (-2 * cIzq) + (2 * cDer) + (4 * latDer);
  return suma / activos;
}

void moverMotores(int pwmIzq, int pwmDer) {
  pwmIzq = constrain(pwmIzq, -velocidadMax, velocidadMax);
  pwmDer = constrain(pwmDer, -velocidadMax, velocidadMax);

  if (pwmIzq >= 0) {
    analogWrite(IN1_MOTOR_IZQ, pwmIzq);
    analogWrite(IN2_MOTOR_IZQ, 0);
  } else {
    analogWrite(IN1_MOTOR_IZQ, 0);
    analogWrite(IN2_MOTOR_IZQ, abs(pwmIzq));
  }

  if (pwmDer >= 0) {
    analogWrite(IN3_MOTOR_DER, pwmDer);
    analogWrite(IN4_MOTOR_DER, 0);
  } else {
    analogWrite(IN3_MOTOR_DER, 0);
    analogWrite(IN4_MOTOR_DER, abs(pwmDer));
  }
}

// =====================================================================
// CLASIFICACIÓN DE COLOR Y NVS
// =====================================================================

String identificarColor(uint16_t r, uint16_t g, uint16_t b, uint16_t c) {
  if (c < 150) return "OSCURO / NEGRO";
  if (c > 9800) return "SATURADO (BAJAR LED)";

  float total = r + g + b;
  if (total == 0) return "DESCONOCIDO";

  float normR = (float)r / total;
  float normG = (float)g / total;
  float normB = (float)b / total;

  if (normR > 0.42 && normG < 0.35) return "ROJO";
  if (normG > normB && (normG - normB) > 0.05) return "VERDE";
  if (normB >= normG || (normB - normG) > -0.05) {
    if (normB > 0.32) return "AZUL";
  }

  return "BLANCO / OTRO";
}

void actualizarLEDEstado() {
  if (robotActivo) {
    neopixelWrite(PIN_RGB_BUILTIN, 0, brilloNeoPixel, 0);
  } else {
    neopixelWrite(PIN_RGB_BUILTIN, brilloNeoPixel, 0, 0);
  }
}

void cargarParametrosNVS() {
  preferences.begin("pid_config", true);
  Kp = preferences.getFloat("kp", 20.0);
  Ki = preferences.getFloat("ki", 0.0);
  Kd = preferences.getFloat("kd", 12.0);
  velocidadBase  = preferences.getInt("vBase", 110);
  velocidadMax   = preferences.getInt("vMax", 160);
  balanceMotores = preferences.getInt("balance", 0);
  frecuenciaPWM  = preferences.getInt("fPwm", 500);
  girosHabilitados = preferences.getBool("giros", false);
  umbralGiro = preferences.getInt("umbral", 2000);
  brilloNeoPixel = preferences.getInt("bNeo", 255);
  brilloLED_TCS  = preferences.getInt("bTCS", 180);
  preferences.end();
}

void guardarParametrosNVS() {
  preferences.begin("pid_config", false);
  preferences.putFloat("kp", Kp);
  preferences.putFloat("ki", Ki);
  preferences.putFloat("kd", Kd);
  preferences.putInt("vBase", velocidadBase);
  preferences.putInt("vMax", velocidadMax);
  preferences.putInt("balance", balanceMotores);
  preferences.putInt("fPwm", frecuenciaPWM);
  preferences.putBool("giros", girosHabilitados);
  preferences.putInt("umbral", umbralGiro);
  preferences.putInt("bNeo", brilloNeoPixel);
  preferences.putInt("bTCS", brilloLED_TCS);
  preferences.end();
}

void manejarRoot() {
  server.send(200, "text/html", HTML_DASHBOARD);
}

void manejarEstado() {
  // Búfer fijo en lugar de concatenar String (evita fragmentar el heap)
  static char json[768];
  snprintf(json, sizeof(json),
    "{\"ir\":[%d,%d,%d,%d,%d,%d,%d],"
    "\"rgb\":{\"r\":%u,\"g\":%u,\"b\":%u,\"c\":%u},"
    "\"color\":\"%s\",\"activo\":%s,\"giros\":%s,\"umbral\":%d,\"proxGiro\":%d,"
    "\"kp\":%.2f,\"ki\":%.2f,\"kd\":%.2f,"
    "\"vBase\":%d,\"vMax\":%d,\"balance\":%d,\"fPwm\":%d,\"bNeo\":%d,\"bTCS\":%d,"
    "\"causaRst\":\"%s\",\"uptime\":%lu}",
    lecturasIR[0], lecturasIR[1], lecturasIR[2], lecturasIR[3], lecturasIR[4], lecturasIR[5], lecturasIR[6],
    rgbR, rgbG, rgbB, rgbC,
    colorDetectado.c_str(), robotActivo ? "true" : "false", girosHabilitados ? "true" : "false",
    umbralGiro, direccionProximoGiro,
    Kp, Ki, Kd,
    velocidadBase, velocidadMax, balanceMotores, frecuenciaPWM, brilloNeoPixel, brilloLED_TCS,
    causaReinicioStr.c_str(), millis() / 1000);
  server.send(200, "application/json", json);
}

void manejarActualizar() {
  bool huboCambioParametros = false;

  if (server.hasArg("activo")) {
    bool nuevoEstado = (server.arg("activo").toInt() == 1);
    if (nuevoEstado && !robotActivo) {
      // Arranque limpio: descarta el estado PID de la carrera anterior
      error = 0;
      ultimoError = 0;
      integral = 0;
      derivativa = 0;
    }
    robotActivo = nuevoEstado;
    actualizarLEDEstado();
  }
  if (server.hasArg("giros")) { girosHabilitados = (server.arg("giros").toInt() == 1); huboCambioParametros = true; }
  if (server.hasArg("umbral")) { umbralGiro = constrain(server.arg("umbral").toInt(), 0, 4095); huboCambioParametros = true; }
  if (server.hasArg("kp")) { Kp = server.arg("kp").toFloat(); huboCambioParametros = true; }
  if (server.hasArg("ki")) { Ki = server.arg("ki").toFloat(); huboCambioParametros = true; }
  if (server.hasArg("kd")) { Kd = server.arg("kd").toFloat(); huboCambioParametros = true; }
  if (server.hasArg("vBase")) { velocidadBase = constrain(server.arg("vBase").toInt(), 0, 255); huboCambioParametros = true; }
  if (server.hasArg("vMax")) { velocidadMax = constrain(server.arg("vMax").toInt(), 0, 255); huboCambioParametros = true; }
  if (server.hasArg("balance")) { balanceMotores = constrain(server.arg("balance").toInt(), -100, 100); huboCambioParametros = true; }

  if (server.hasArg("fPwm")) {
    frecuenciaPWM = constrain(server.arg("fPwm").toInt(), 100, 40000);
    const uint8_t pinesMotores[] = {IN1_MOTOR_IZQ, IN2_MOTOR_IZQ, IN3_MOTOR_DER, IN4_MOTOR_DER};
    for (uint8_t pin : pinesMotores) {
        analogWriteFrequency(pin, frecuenciaPWM);
    }
    huboCambioParametros = true; 
  }
  
  if (server.hasArg("bNeo")) { 
    brilloNeoPixel = constrain(server.arg("bNeo").toInt(), 0, 255); 
    actualizarLEDEstado(); 
    huboCambioParametros = true; 
  }
  if (server.hasArg("bTCS")) { 
    brilloLED_TCS = constrain(server.arg("bTCS").toInt(), 0, 255); 
    analogWrite(PIN_TCS_LED, brilloLED_TCS); 
    huboCambioParametros = true; 
  }

  if (huboCambioParametros) {
    guardarParametrosNVS();
  }

  server.send(200, "text/plain", "OK");
}