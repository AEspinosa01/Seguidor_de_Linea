// =====================================================================
// ESCLAVO DE SENSORES Y ACTUADORES (CEREBRO: RASPBERRY PI 5)
// Placa: ESP32-S3 DevKit | Driver: MX1508 / MX1616
// Lee los sensores y se los envía a la Raspberry Pi; aplica a motores y
// LEDs lo que la Pi ordena. Aquí no se toma ninguna decisión de control.
// Documentación: ../RaspberryPi5/FUNCIONAMIENTO.md
// =====================================================================

#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_TCS34725.h>
#include "esp_system.h"

#ifndef PIN_RGB_BUILTIN
#define PIN_RGB_BUILTIN 38
#endif

// --- ENLACE CON LA RASPBERRY PI 5 (UART0) ---
#define PIN_ENLACE_RX  44   // U0RXD <- TX de la Pi (GPIO 14, pin físico 8)
#define PIN_ENLACE_TX  43   // U0TXD -> RX de la Pi (GPIO 15, pin físico 10)
const unsigned long BAUDIOS_ENLACE = 460800;

#define ENLACE Serial0

// --- CONFIGURACIÓN DE PINES I2C Y TCS34725 ---
#define PIN_SDA       11
#define PIN_SCL       12
#define PIN_TCS_LED   13
#define PIN_TCS_INT   14

// Ganancia 16x: con 4x el fondo blanco solo daba ~730 cuentas de CLEAR y la línea ~60, y el
// ruido producía lecturas de color falsas. Con 24 ms de integración el máximo es 10240 cuentas.
Adafruit_TCS34725 tcs = Adafruit_TCS34725(TCS34725_INTEGRATIONTIME_24MS, TCS34725_GAIN_16X);
bool tcsConectado = false;
uint16_t rgbR = 0, rgbG = 0, rgbB = 0, rgbC = 0;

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

// Valores de arranque: la Pi envía los suyos (F y L) en cuanto detecta al ESP32
int frecuenciaPWM = 16000;
const int RESOLUCION_PWM  = 8;
const int PWM_MAXIMO = (1 << RESOLUCION_PWM) - 1;

int brilloLED_TCS  = 1;

int lecturasIR[7] = {0, 0, 0, 0, 0, 0, 0};

// Periodo de muestreo de los IR: marca el ritmo del PID de la Pi (una orden M por trama S)
unsigned long ultimoTiempoPID = 0;
const unsigned long INTERVALO_PID = 10;

unsigned long ultimoTiempoRGB = 0;
unsigned long INTERVALO_RGB = 100; // ms entre lecturas de color; la Pi lo ajusta con I,<ms>

unsigned long ultimoTiempoInfo = 0;
const unsigned long INTERVALO_INFO = 1000;

// --- FAILSAFE DEL ENLACE ---
// Si la Pi deja de mandar órdenes de motor, se paran los motores y el NeoPixel se pone naranja
const unsigned long TIMEOUT_ENLACE = 200;
unsigned long ultimoComandoMotores = 0;
bool enlaceVivo = false;
uint8_t colorLED[3] = {0, 0, 0}; // Último color ordenado por la Pi
const uint8_t NARANJA[3] = {64, 25, 0};

char bufferEnlace[64];
uint8_t largoEnlace = 0;
unsigned long tramasErroneas = 0;

String causaReinicioStr = "";

// Prototipos
String obtenerCausaReinicio();
void leerSensoresDigitales(int &latIzq, int &cIzq, int &centro, int &cDer, int &latDer);
void moverMotores(int pwmIzq, int pwmDer);
void escribirNeoPixel(const uint8_t color[3]);
void enviarTrama(const char* cuerpo);
void enviarInfo(char tipo);
void leerEnlace();
bool verificarTrama(char* linea);
void procesarComando(char* linea);

void setup() {
#if ARDUINO_USB_CDC_ON_BOOT
  Serial.begin(115200); // Depuración por el USB nativo
#endif
  // Sin "USB CDC On Boot", Serial es la misma UART0 y la depuración viaja por el enlace
  ENLACE.setTxBufferSize(256);
  ENLACE.begin(BAUDIOS_ENLACE, SERIAL_8N1, PIN_ENLACE_RX, PIN_ENLACE_TX);

  // Los mensajes de depuración empiezan con '#': la Pi los muestra en su log y no los interpreta
  causaReinicioStr = obtenerCausaReinicio();
  Serial.print("# -> Causa del último reinicio: ");
  Serial.println(causaReinicioStr);

  escribirNeoPixel(NARANJA);

  pinMode(PIN_TCS_LED, OUTPUT);
  analogWriteFrequency(PIN_TCS_LED, frecuenciaPWM);
  analogWriteResolution(PIN_TCS_LED, RESOLUCION_PWM);
  analogWrite(PIN_TCS_LED, brilloLED_TCS);

  Wire.begin(PIN_SDA, PIN_SCL);
  if (tcs.begin()) {
    Serial.println("# -> Sensor TCS34725 detectado.");
    tcsConectado = true;
  } else {
    Serial.println("# ! ADVERTENCIA: TCS34725 no encontrado en bus I2C.");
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

  // Saludo de arranque: le dice a la Pi que el ESP32 acaba de (re)iniciar
  enviarInfo('H');
  ultimoTiempoInfo = millis();
  Serial.println("# -> Esperando órdenes de la Raspberry Pi...");
}

void loop() {
  leerEnlace();

  unsigned long ahora = millis();

  if (tcsConectado && (ahora - ultimoTiempoRGB >= INTERVALO_RGB)) {
    ultimoTiempoRGB = ahora;
    // Lectura directa de registros: getRawData() bloquea ~25 ms (tiempo de integración)
    rgbC = tcs.read16(TCS34725_CDATAL);
    rgbR = tcs.read16(TCS34725_RDATAL);
    rgbG = tcs.read16(TCS34725_GDATAL);
    rgbB = tcs.read16(TCS34725_BDATAL);

    char cuerpo[40];
    snprintf(cuerpo, sizeof(cuerpo), "C,%u,%u,%u,%u", rgbR, rgbG, rgbB, rgbC);
    enviarTrama(cuerpo);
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

    char cuerpo[48];
    snprintf(cuerpo, sizeof(cuerpo), "S,%d,%d,%d,%d,%d,%d,%d",
      lecturasIR[0], lecturasIR[1], lecturasIR[2], lecturasIR[3], lecturasIR[4], lecturasIR[5], lecturasIR[6]);
    enviarTrama(cuerpo);
  }

  if (ahora - ultimoTiempoInfo >= INTERVALO_INFO) {
    ultimoTiempoInfo = ahora;
    enviarInfo('I');
  }

  if (enlaceVivo && (ahora - ultimoComandoMotores > TIMEOUT_ENLACE)) {
    enlaceVivo = false;
    moverMotores(0, 0);
    escribirNeoPixel(NARANJA);
    Serial.println("# ! Sin órdenes de la Raspberry Pi: motores detenidos.");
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
// SENSORES Y ACTUADORES
// =====================================================================

void leerSensoresDigitales(int &latIzq, int &cIzq, int &centro, int &cDer, int &latDer) {
  latIzq = !digitalRead(SENSOR_IR_LAT_IZQ);
  cIzq   = !digitalRead(SENSOR_IR_CENT_IZQ);
  centro = !digitalRead(SENSOR_IR_CENTRO);
  cDer   = !digitalRead(SENSOR_IR_CENT_DER);
  latDer = !digitalRead(SENSOR_IR_LAT_DER);
}

// Solo limita al rango del PWM; el límite velocidadMax lo aplica la Pi
void moverMotores(int pwmIzq, int pwmDer) {
  pwmIzq = constrain(pwmIzq, -PWM_MAXIMO, PWM_MAXIMO);
  pwmDer = constrain(pwmDer, -PWM_MAXIMO, PWM_MAXIMO);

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

void escribirNeoPixel(const uint8_t color[3]) {
  neopixelWrite(PIN_RGB_BUILTIN, color[0], color[1], color[2]);
}

// =====================================================================
// PROTOCOLO CON LA RASPBERRY PI
// Cada trama es una línea "<cuerpo>*<XX>\n", con XX = XOR de los bytes
// del cuerpo en hexadecimal (como NMEA). Ver FUNCIONAMIENTO.md.
// =====================================================================

void enviarTrama(const char* cuerpo) {
  uint8_t suma = 0;
  for (const char* p = cuerpo; *p; p++) suma ^= (uint8_t)*p;
  char cola[6];
  snprintf(cola, sizeof(cola), "*%02X\n", suma);
  ENLACE.print(cuerpo);
  ENLACE.print(cola);
}

// H = recién arrancado, I = informe periódico. La causa va al final porque es texto libre.
void enviarInfo(char tipo) {
  char cuerpo[128];
  snprintf(cuerpo, sizeof(cuerpo), "%c,%lu,%d,%lu,%s",
    tipo, millis() / 1000, tcsConectado ? 1 : 0, tramasErroneas, causaReinicioStr.c_str());
  enviarTrama(cuerpo);
}

void leerEnlace() {
  while (ENLACE.available()) {
    char c = ENLACE.read();
    if (c == '\n') {
      bufferEnlace[largoEnlace] = '\0';
      procesarComando(bufferEnlace);
      largoEnlace = 0;
    } else if (largoEnlace < sizeof(bufferEnlace) - 1) {
      bufferEnlace[largoEnlace++] = c;
    } else {
      largoEnlace = 0; // Línea demasiado larga: se descarta (el resto fallará el checksum)
    }
  }
}

// Comprueba el checksum y deja en la línea solo el cuerpo
bool verificarTrama(char* linea) {
  size_t largo = strlen(linea);
  if (largo > 0 && linea[largo - 1] == '\r') linea[--largo] = '\0';

  char* asterisco = strrchr(linea, '*');
  if (asterisco == NULL || strlen(asterisco) != 3) return false;
  if (!isxdigit(asterisco[1]) || !isxdigit(asterisco[2])) return false;

  uint8_t suma = 0;
  for (char* p = linea; p < asterisco; p++) suma ^= (uint8_t)*p;
  uint8_t recibida = (uint8_t)strtoul(asterisco + 1, NULL, 16);

  *asterisco = '\0';
  return suma == recibida;
}

void procesarComando(char* linea) {
  if (linea[0] == '\0') return;
  if (!verificarTrama(linea)) {
    tramasErroneas++;
    return;
  }

  int a, b, c;
  switch (linea[0]) {
    case 'M': // M,<pwmIzq>,<pwmDer>: velocidades con signo
      if (sscanf(linea, "M,%d,%d", &a, &b) == 2) {
        moverMotores(a, b);
        ultimoComandoMotores = millis();
        if (!enlaceVivo) {
          enlaceVivo = true;
          escribirNeoPixel(colorLED);
        }
        return;
      }
      break;

    case 'F': // F,<hz>: frecuencia PWM de los motores
      if (sscanf(linea, "F,%d", &a) == 1) {
        frecuenciaPWM = constrain(a, 100, 40000);
        const uint8_t pinesMotores[] = {IN1_MOTOR_IZQ, IN2_MOTOR_IZQ, IN3_MOTOR_DER, IN4_MOTOR_DER};
        for (uint8_t pin : pinesMotores) {
          analogWriteFrequency(pin, frecuenciaPWM);
        }
        return;
      }
      break;

    case 'L': // L,<brillo>: LED del TCS
      if (sscanf(linea, "L,%d", &a) == 1) {
        brilloLED_TCS = constrain(a, 0, PWM_MAXIMO);
        analogWrite(PIN_TCS_LED, brilloLED_TCS);
        return;
      }
      break;

    case 'I': // I,<ms>: intervalo entre lecturas de color
      if (sscanf(linea, "I,%d", &a) == 1) {
        INTERVALO_RGB = constrain(a, 20, 500);
        return;
      }
      break;

    case 'N': // N,<r>,<g>,<b>: NeoPixel
      if (sscanf(linea, "N,%d,%d,%d", &a, &b, &c) == 3) {
        colorLED[0] = constrain(a, 0, 255);
        colorLED[1] = constrain(b, 0, 255);
        colorLED[2] = constrain(c, 0, 255);
        escribirNeoPixel(colorLED);
        return;
      }
      break;
  }
  tramasErroneas++; // Checksum válido pero orden desconocida o mal formada
}
