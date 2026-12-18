# -*- coding: utf-8 -*-
"""Catálogo de estrategias del analista con su historial medido en oro M5.

Los números salen de scripts/mide_analista.py (12 meses, 802 trades,
entrada en zona, stop estructural, objetivo por liquidez, criterio pesimista).
Se usa para que el analista hable como especialista: cada plan lleva su
historial y solo se da por operable lo que tiene muestra suficiente y
ventaja positiva (lo que funciona día tras día con datos, no corazonadas).

'prioridad' = R medio ajustado por tamaño de muestra: R * n / (n + 30).
Premia la ventaja medida y penaliza las muestras cortas (un 100% con 2
casos no puede competir con un 74% con 241).

NOTA (2026-12-19): estos números se midieron con el motor ANTERIOR al fix
de unidades de timestamp de smc.py, en el que la frescura de barridos y
desplazamientos estaba desactivada de hecho (age siempre 0). Con el motor
corregido el analista dispara esos setups solo con barridos ≤ 4 h y
desplazamientos ≤ 2 h, es decir, un subconjunto de lo medido. Conviene
re-medir (python scripts/mide_analista.py 12 8) y actualizar esta tabla.

Otra condición de la medición: los instantes evaluados caen SOLO en las
ventanas Londres 02:00-05:00 NY y NY 08:00-12:00 NY (mide_analista.py las
exige). Fuera de esas horas el historial no fue medido.
"""
from __future__ import annotations

# nombre del setup -> historial medido (n, % ganadas, R medio, R:R medio, breakeven %)
# Medición: scripts/mide_analista.py 12 8 (2025-12-21 → 2026-12-15, 802 trades).
# Solo setups con zona OB/FVG (el plan sin zona se descartó por R ≈ 0).
HISTORIAL: dict[str, dict] = {
    "Barrido + reversión": {"n": 241, "win": 73.9, "r": 0.477, "rr": 1.93, "be": 34.1},
    "Retroceso a FVG (barrido en contra)": {"n": 371, "win": 72.0, "r": 0.439, "rr": 2.04, "be": 32.9},
    "Retroceso a order block (barrido en contra)": {"n": 65, "win": 69.2, "r": 0.385, "rr": 1.79, "be": 35.9},
    "Retroceso a order block": {"n": 15, "win": 80.0, "r": 0.600, "rr": 1.85, "be": 35.1},
    "Retroceso a FVG": {"n": 100, "win": 63.0, "r": 0.260, "rr": 2.04, "be": 32.9},
    "Retroceso a FVG + desplazamiento": {"n": 8, "win": 75.0, "r": 0.500, "rr": 1.87, "be": 34.8},
    "Retroceso a order block + desplazamiento": {"n": 2, "win": 100.0, "r": 1.000, "rr": 1.34, "be": 42.8},
}

# Criterio para dar un setup por seguro (operable):
#   R medio <= 0                      -> sin_ventaja   (no se opera)
#   R medio > 0 y n >= MIN_MUESTRA    -> validado      (probado, sí se opera)
#   R medio > 0 y n <  MIN_MUESTRA    -> muestra_baja  (prometedor, aún no se opera)
# Un setup que no está en HISTORIAL no tiene historial medido y tampoco se opera.
MIN_MUESTRA = 60

ETIQUETAS = {
    "validado": "Probado",
    "muestra_baja": "Muestra baja",
    "sin_ventaja": "Sin ventaja",
}


def prioridad(hist: dict | None) -> float:
    if not hist:
        return 0.0
    n = float(hist.get("n") or 0)
    r = float(hist.get("r") or 0)
    return round(r * n / (n + 30.0), 3)


def evaluar(name: str | None) -> dict | None:
    """Historial del setup + veredicto del especialista (validado / muestra_baja / sin_ventaja)."""
    if not name:
        return None
    h = HISTORIAL.get(name)
    if h is None:
        return None
    n = int(h.get("n") or 0)
    r = float(h.get("r") or 0)
    win = float(h.get("win") or 0)
    be = float(h.get("be") or 0)
    if r <= 0:
        estado = "sin_ventaja"
    elif n >= MIN_MUESTRA:
        estado = "validado"
    else:
        estado = "muestra_baja"
    return {
        **h,
        "prioridad": prioridad(h),
        "ventaja": round(win - be, 1),
        "estado": estado,
        "etiqueta": ETIQUETAS[estado],
        "seguro": estado == "validado",
    }


def hist_de(name: str | None) -> dict | None:
    return evaluar(name)


def catalogo() -> list[dict]:
    """Todos los setups medidos, con los probados primero y ordenados por prioridad."""
    items = [{**evaluar(name), "name": name} for name in HISTORIAL]
    items.sort(key=lambda x: (0 if x.get("seguro") else 1, -(x.get("prioridad") or 0)))
    return items
