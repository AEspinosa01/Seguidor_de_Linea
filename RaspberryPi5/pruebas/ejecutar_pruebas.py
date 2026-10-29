#!/usr/bin/env python3
# Ejecuta todas las pruebas de simulación de cerebro.py (sin hardware: no hacen falta
# el ESP32 ni pyserial). Uso, desde cualquier carpeta:
#     python RaspberryPi5/pruebas/ejecutar_pruebas.py
# Los análisis de la carpeta analisis/ no se ejecutan aquí: se lanzan a mano.

import glob
import os
import subprocess
import sys

DIRECTORIO = os.path.dirname(os.path.abspath(__file__))
CEREBRO = os.path.join(DIRECTORIO, "..")


def main():
    pruebas = sorted(glob.glob(os.path.join(DIRECTORIO, "prueba_*.py")))
    fallidas = []
    for prueba in pruebas:
        nombre = os.path.basename(prueba)
        # -I: aislado de paquetes del usuario; -B: no deja __pycache__ junto a cerebro.py
        resultado = subprocess.run([sys.executable, "-I", "-B", prueba, CEREBRO],
                                   capture_output=True, text=True, encoding="utf-8")
        if resultado.returncode == 0:
            print(f"OK     {nombre}")
        else:
            fallidas.append(nombre)
            print(f"FALLA  {nombre}")
            print(resultado.stdout + resultado.stderr)

    print()
    if fallidas:
        print(f"{len(fallidas)} de {len(pruebas)} pruebas fallaron: {', '.join(fallidas)}")
        sys.exit(1)
    print(f"Las {len(pruebas)} pruebas pasaron.")


if __name__ == "__main__":
    main()
