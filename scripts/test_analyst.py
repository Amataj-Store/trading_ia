"""Pruebas rápidas del analista v2 con escenarios sintéticos.

Uso: python scripts/test_analyst.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.analyst import build_analyst  # noqa: E402

CONFIG = {"contract_size": 100, "tick_size": 0.01, "tick_value": 0.1, "point": 0.01, "spread_points": 14}


def session(key=None, name="Fuera", upcoming=None):
    active = None
    if key:
        active = {"key": key, "name": name, "remaining_min": 90, "high": 3720, "low": 3690}
    return {
        "active": active,
        "upcoming": upcoming or [{"label": "Abre Londres", "minutes": 240}],
        "box": {"high": 3718, "low": 3698, "date": "2026-12-11"},
    }


def smc_base(bias="neutral", price=3700, atr=4.0, structure="mixta", pos=0.5, zone=None, sweeps=None):
    pd = {
        "high": 3740,
        "low": 3660,
        "eq": 3700,
        "pos": pos,
        "zone": "premium" if pos > 0.62 else "descuento" if pos < 0.38 else "equilibrio",
    }
    blocks = []
    if zone:
        blocks.append(zone)
    return {
        "bias": bias,
        "atr": atr,
        "price": price,
        "structure": structure,
        "ema50": price - 1,
        "ema200": price - 2,
        "events": [
            {"type": "BOS", "dir": "up" if "alcista" in bias else "down", "level": price - 8, "strength": 1.2,
             "time": 1796950000}
        ],
        "swings": [
            {"type": "low", "price": price - 7, "time": 1796940000},
            {"type": "high", "price": price + 9, "time": 1796945000},
        ],
        "orderBlocks": blocks,
        "fvgs": [],
        "sweeps": sweeps or [],
        "liquidity": [{"type": "EQL", "price": price - 12}, {"type": "EQH", "price": price + 14}],
        "premiumDiscount": pd,
    }


def levels(price=3700):
    return {
        "levels": [
            {"label": "Máximo del día", "price": price + 40, "kind": "day", "source": "day"},
            {"label": "PDH · máximo ayer", "price": price + 24, "kind": "pdh", "source": "prev-day"},
            {"label": "Caja NY · máximo", "price": price + 12, "kind": "box", "source": "ny-box"},
            {"label": "Redondo", "price": round(price / 10) * 10, "kind": "round", "source": "round"},
            {"label": "Caja NY · mínimo", "price": price - 12, "kind": "box", "source": "ny-box"},
            {"label": "PDL · mínimo ayer", "price": price - 24, "kind": "pdl", "source": "prev-day"},
            {"label": "Mínimo del día", "price": price - 40, "kind": "day", "source": "day"},
        ]
    }


def quote(price=3700, spread=0.14, t=1796950000):
    return {"mid": price, "bid": price - spread / 2, "ask": price + spread / 2, "spread": spread,
            "spread_points": round(spread / 0.01), "time": t, "ny_time": "10:30"}


def run(name, smc, ses, lv, q, htf=None):
    a = build_analyst(smc, ses, lv, q, CONFIG, "5m", htf=htf)
    show = {k: a.get(k) for k in ("state", "direction", "confidence", "quality", "tradeable", "headline")}
    show["entry"] = a.get("entry")
    show["invalid"] = a.get("invalid")
    show["target"] = a.get("target")
    show["rr"] = a.get("rr")
    show["setup"] = (a.get("setup") or {}).get("name")
    show["htf"] = (a.get("htf") or {}).get("alignment")
    show["warnings"] = a.get("warnings")
    print(f"\n=== {name} ===")
    print(json.dumps(show, ensure_ascii=False, indent=1))
    return a


print("Pruebas analista v2")
htf_up = {"15m": {"bias": "alcista", "score": 4, "structure": "HH/HL"},
          "1h": {"bias": "sesgo alcista", "score": 3, "structure": "HH/HL"},
          "4h": {"bias": "alcista", "score": 5, "structure": "HH/HL"}}
htf_down = {"15m": {"bias": "bajista", "score": -4, "structure": "LH/LL"},
            "1h": {"bias": "bajista", "score": -5, "structure": "LH/LL"},
            "4h": {"bias": "sesgo bajista", "score": -2, "structure": "mixta"}}

bull_zone = {"dir": "bull", "top": 3702, "bottom": 3696, "status": "fresca", "strength": 1.4, "event_type": "BOS"}
bear_zone = {"dir": "bear", "top": 3704, "bottom": 3698, "status": "fresca", "strength": 1.2, "event_type": "BOS"}

# 1) Neutral: bilateral con objetivos cercanos, no el máximo del día
run("Neutral bilateral", smc_base(), session(), levels(), quote(), htf=None)

# 2) Largo dentro de OB, NY, barrido de mínimos, HTF a favor
a = run("Largo en zona", smc_base("alcista", price=3700, structure="HH/HL", pos=0.42, zone=bull_zone,
                                  sweeps=[{"type": "low", "dir": "up", "level": 3694, "time": 1796947000}]),
        session("ny", "Nueva York"), levels(), quote(), htf=htf_up)

# 3) Bajista en Londres con HTF en contra
run("Bajista en Londres", smc_base("bajista", price=3702, structure="LH/LL", pos=0.68, zone=bear_zone),
    session("londres", "Londres"), levels(), quote(3702), htf=htf_up)

# 4) Fuera de ventana
run("Fuera de ventana", smc_base("alcista", structure="HH/HL", pos=0.4, zone=bull_zone),
    session(None, "Fuera", [{"label": "Abre Nueva York", "minutes": 120}]), levels(), quote(), htf=htf_up)

# 5) Spread alto
run("Spread alto", smc_base("alcista", structure="HH/HL", pos=0.4, zone=bull_zone),
    session("ny", "Nueva York"), levels(), quote(3700, spread=0.9), htf=htf_up)

# 6) Sin restricción horaria: misma lectura fuera de Londres/NY que dentro
a_out = build_analyst(
    smc_base("alcista", structure="HH/HL", pos=0.4, zone=bull_zone),
    session(None, "Fuera", [{"label": "Abre Nueva York", "minutes": 120}]),
    levels(), quote(), CONFIG, "5m", htf=htf_up,
)
a_ny = build_analyst(
    smc_base("alcista", structure="HH/HL", pos=0.4, zone=bull_zone),
    session("ny", "Nueva York"),
    levels(), quote(), CONFIG, "5m", htf=htf_up,
)
assert a_out["state"] == a_ny["state"], (a_out["state"], a_ny["state"])
assert a_out["tradeable"] == a_ny["tradeable"], (a_out["tradeable"], a_ny["tradeable"])
assert a_out["confidence"] == a_ny["confidence"], (a_out["confidence"], a_ny["confidence"])
assert a_out["state"] != "fuera"
assert not any("Fuera de Londres/NY" in w for w in a_out["warnings"]), a_out["warnings"]
print("\nPASS: el analista responde igual a cualquier hora (sin restricción Londres/NY)")

print("\nOK: escenarios generados")
