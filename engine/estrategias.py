# -*- coding: utf-8 -*-
"""Catálogo de estrategias del analista con su historial medido en oro M5.

Los números salen de scripts/mide_analista.py (12 meses, 785 trades,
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
# Medición: scripts/mide_analista.py 12 8 (2025-12-23 a 2026-12-18, 785 trades, HTF convención A, snapshot congelado, spread variable por hora).
# Solo setups con zona OB/FVG (el plan sin zona se descartó por R ≈ 0).
HISTORIAL: dict[str, dict] = {
    "Retroceso a FVG + desplazamiento": {"n": 5, "win": 60.0, "r": 0.814, "rr": 1.86, "be": 35.0},
    "Retroceso a order block + desplazamiento": {"n": 1, "win": 100.0, "r": 2.94, "rr": 2.94, "be": 25.4},
    "Retroceso a FVG": {"n": 92, "win": 70.7, "r": 1.148, "rr": 2.08, "be": 32.5},
    "Retroceso a FVG (barrido en contra)": {"n": 374, "win": 65.0, "r": 0.916, "rr": 2.03, "be": 33.0},
    "Barrido + reversión": {"n": 231, "win": 70.6, "r": 1.05, "rr": 1.93, "be": 34.1},
    "Retroceso a order block (barrido en contra)": {"n": 60, "win": 68.3, "r": 0.885, "rr": 1.79, "be": 35.8},
    "Retroceso a order block": {"n": 22, "win": 68.2, "r": 0.905, "rr": 1.82, "be": 35.5},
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