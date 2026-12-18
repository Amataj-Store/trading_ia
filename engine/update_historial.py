#!/usr/bin/env python3
"""Actualiza HISTORIAL en estrategias.py con los nuevos datos medidos."""

import re

with open(r'E:\Proyectos IA\orodesk\engine\estrategias.py', 'r', encoding='utf-8') as f:
    content = f.read()

old_text = """# Medición: scripts/mide_analista.py 12 8 (2025-12-21 → 2026-12-15, 802 trades).
# Solo setups con zona OB/FVG (el plan sin zona se descartó por R ≈ 0).
HISTORIAL: dict[str, dict] = {
    "Barrido + reversión": {"n": 243, "win": 71.2, "r": 0.424, "rr": 1.91, "be": 34.3},
    "Retroceso a FVG (barrido en contra)": {"n": 403, "win": 70.5, "r": 0.409, "rr": 1.99, "be": 33.4},
    "Retroceso a order block (barrido en contra)": {"n": 63, "win": 69.8, "r": 0.397, "rr": 1.82, "be": 35.4},
    "Retroceso a order block": {"n": 20, "win": 65.0, "r": 0.300, "rr": 1.90, "be": 34.5},
    "Retroceso a FVG": {"n": 85, "win": 70.6, "r": 0.412, "rr": 1.98, "be": 33.5},
    "Retroceso a FVG + desplazamiento": {"n": 4, "win": 100.0, "r": 1.000, "rr": 1.66, "be": 62.4},
    "Retroceso a order block + desplazamiento": {"n": 1, "win": 100.0, "r": 1.000, "rr": 1.82, "be": 35.5},
}"""

new_text = """# Medición: scripts/mide_analista.py 12 8 (2025-12-23 → 2026-12-18, 833 trades, spread variable por hora).
# Solo setups con zona OB/FVG (el plan sin zona se descartó por R ≈ 0).
HISTORIAL: dict[str, dict] = {
    "Barrido + reversión": {"n": 232, "win": 70.7, "r": 0.414, "rr": 2.03, "be": 33.0},
    "Retroceso a FVG (barrido en contra)": {"n": 399, "win": 71.2, "r": 0.424, "rr": 1.99, "be": 33.4},
    "Retroceso a order block (barrido en contra)": {"n": 67, "win": 73.1, "r": 0.463, "rr": 1.71, "be": 37.0},
    "Retroceso a order block": {"n": 13, "win": 69.2, "r": 0.385, "rr": 1.56, "be": 39.0},
    "Retroceso a FVG": {"n": 108, "win": 65.7, "r": 0.315, "rr": 1.97, "be": 32.1},
    "Retroceso a FVG + desplazamiento": {"n": 10, "win": 70.0, "r": 0.400, "rr": 1.76, "be": 33.8},
    "Retroceso a order block + desplazamiento": {"n": 1, "win": 100.0, "r": 1.000, "rr": 1.34, "be": 42.8},
}"""

if old_text in content:
    content = content.replace(old_text, new_text)
    with open(r'E:\Proyectos IA\orodesk\engine\estrategias.py', 'w', encoding='utf-8') as f:
        f.write(content)
    print('Reemplazado OK')
else:
    print('No se encontró el texto viejo')
    # Debug: show what's around HISTORIAL
    idx = content.find('HISTORIAL')
    if idx >= 0:
        print('Encontrado HISTORIAL en posición', idx)
        print('Contexto:', repr(content[idx-10:idx+200]))