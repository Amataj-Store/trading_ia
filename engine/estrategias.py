# -*- coding: utf-8 -*-
"""Catálogo de estrategias del analista con su historial medido en oro M5.

Los números salen de scripts/mide_analista.py (12 meses, 833 trades,
entrada en zona, stop estructural, objetivo por liquidez, criterio pesimista).
Se usa para que el analista hable como especialista: cada plan lleva su
historial y solo se da por operable lo que tiene muestra suficiente y
ventaja positiva (lo que funciona día tras día con datos, no corazonadas).

'prioridad' = R medio ajustado por tamaño de muestra: R * n / (n + 30).
Premia la ventaja medida y penaliza las muestras cortas (un 100% con 2
casos no puede competir con un 74% con 241).
"""

from __future__ import annotations

# nombre del setup -> historial medido (n, % ganadas, R medio, R:R medio, breakeven %)
# Medición: scripts/mide_analista.py 12 8 (2025-12-23 → 2026-12-18, 833 trades, spread variable por hora).
# Solo setups con zona OB/FVG (el plan sin zona se descartó por R ≈ 0).
HISTORIAL: dict[str, dict] = {
    "Barrido + reversión": {"n": 232, "win": 70.7, "r": 0.414, "rr": 2.03, "be": 33.0},
    "Retroceso a FVG (barrido en contra)": {"n": 399, "win": 71.2, "r": 0.424, "rr": 1.99, "be": 33.4},
    "Retroceso a order block (barrido en contra)": {"n": 67, "win": 73.1, "r": 0.463, "rr": 1.71, "be": 37.0},
    "Retroceso a order block": {"n": 13, "win": 69.2, "r": 0.385, "rr": 1.56, "be": 39.0},
    "Retroceso a FVG": {"n": 108, "win": 65.7, "r": 0.315, "rr": 1.97, "be": 32.1},
    "Retroceso a FVG + desplazamiento": {"n": 10, "win": 70.0, "r": 0.400, "rr": 1.76, "be": 33.8},
    "Retroceso a order block + desplazamiento": {"n": 1, "win": 100.0, "r": 1.000, "rr": 1.34, "be": 42.8},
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