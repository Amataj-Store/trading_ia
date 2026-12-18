# -*- coding: utf-8 -*-
"""Verifica: el analista en vivo selecciona FVG 'tocada', pero el HISTORIAL
de estrategias.py se midió (mide_analista.py) solo con FVG 'fresca'.
Regresión del fix: un FVG 'tocada' NO debe generar plan 'Retroceso a FVG'.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.analyst import build_analyst

CONFIG = {"contract_size": 100, "tick_size": 0.01, "tick_value": 0.1, "point": 0.01, "spread_points": 14}

smc = {
    "bias": "alcista", "atr": 4.0, "price": 3700.0, "structure": "HH/HL",
    "ema50": 3699.0, "ema200": 3690.0,
    "events": [{"type": "BOS", "dir": "up", "level": 3692.0, "strength": 1.2, "time": 1796950000}],
    "swings": [{"type": "low", "price": 3693.0, "time": 1796940000}],
    "orderBlocks": [],
    # FVG ALCISTA con status "tocada" (fuera de la muestra medida)
    "fvgs": [{"dir": "bull", "top": 3702.0, "bottom": 3696.0, "mid": 3699.0, "status": "tocada", "strength": 1.4, "time": 1796940000}],
    "sweeps": [], "liquidity": [],
    "premiumDiscount": {"high": 3740, "low": 3660, "eq": 3700, "pos": 0.5, "zone": "equilibrio"},
}
ses = {"active": {"key": "ny", "name": "Nueva York", "remaining_min": 90}, "upcoming": [], "box": None}
lv = {"levels": [{"label": "Redondo", "price": 3710.0, "kind": "round", "source": "round"}]}
quote = {"mid": 3700.0, "bid": 3699.93, "ask": 3700.07, "spread": 0.14, "spread_points": 14, "time": 1796950000, "ny_time": "10:30"}

a = build_analyst(smc, ses, lv, quote, CONFIG, "5m")

# Un FVG 'tocada' no debe generar plan: el setup sería "Sin zona".
zona_fvg_tocada = a["zone"]["type"] == "fvg"
if zona_fvg_tocada:
    print("FAIL: el analista operó un FVG 'tocada' fuera de la muestra medida")
    print("  setup:", a["setup"]["name"])
    sys.exit(1)

# Y un FVG 'fresca' SÍ debe poder generar plan.
smc["fvgs"][0]["status"] = "fresca"
b = build_analyst(smc, ses, lv, quote, CONFIG, "5m")
if b["zone"]["type"] != "fvg":
    print("FAIL: un FVG 'fresca' válida no generó plan")
    sys.exit(1)

print("PASS: FVG 'tocada' fuera del plan, FVG 'fresca' dentro (congruente con la medición)")
