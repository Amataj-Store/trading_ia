"""Pruebas offline del motor (smc + levels + analista) a tres escalas de precio.

Los bugs multi-activo históricos (FVG con umbral fijo, EQH con tolerancia
de oro, niveles redondos de 10 en 10) se detectan aquí sin MT5 ni servidor.

Uso: python scripts/test_engine.py
Exit 0 = todo pasa. Exit 1 = alguna comprobación falla.
"""
from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from engine.analyst import build_analyst
from engine.levels import build_levels
from engine.smc import compute_smc

SCALES = {
    # nombre: (precio, point, contract, digits)
    "oro": (3700.0, 0.01, 100.0, 2),
    "forex": (1.08, 1e-05, 100000.0, 5),
    "indice": (26000.0, 0.1, 1.0, 1),
}

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = ""):
    tag = "PASS" if cond else "FAIL"
    print(f"  [{tag}] {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(name)


def synth(price: float, n: int = 900, seed: int = 7) -> pd.DataFrame:
    """M5 sintético con volatilidad proporcional al precio y un FVG al final."""
    rng = np.random.default_rng(seed)
    step = price * 0.0005
    close = price + np.cumsum(rng.normal(0, step, n)) + np.linspace(0, step * 40, n)
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) + np.abs(rng.normal(0, step * 0.6, n))
    low = np.minimum(open_, close) - np.abs(rng.normal(0, step * 0.6, n))

    # hueco de 3 velas garantizado cerca del final (quedará fresco)
    i = n - 8
    base = high[i - 2]
    g = price * 0.0008
    open_[i] = base + g
    close[i] = base + 2.5 * g
    low[i] = base + 0.8 * g  # low[i] > high[i-2] → FVG alcista
    high[i] = close[i] + 0.5 * g

    idx = pd.date_range("2026-12-09 09:00", periods=n, freq="5min", tz="UTC")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": rng.integers(50, 500, n).astype(float)},
        index=idx,
    )


def fake_sessions() -> dict:
    return {
        "active": {"key": "ny", "name": "Nueva York", "remaining_min": 90},
        "upcoming": [],
        "box": None,
        "days": [],
    }


def main():
    print("Pruebas del motor a tres escalas de precio")
    for name, (price, point, contract, digits) in SCALES.items():
        print(f"\n=== {name} (precio {price}, point {point}) ===")
        df = synth(price)
        smc = compute_smc(df, swing=5, max_bars=900)

        check("smc.atr > 0", (smc.get("atr") or 0) > 0, f"atr={smc.get('atr')}")
        check("sesgo calculado", bool(smc.get("bias")), f"bias={smc.get('bias')}")

        fvgs = smc.get("fvgs") or []
        check("detecta el FVG del hueco", len(fvgs) >= 1, f"n={len(fvgs)}")
        if fvgs:
            gap_ok = all(f["top"] > f["bottom"] for f in fvgs)
            check("FVG con top>bottom", gap_ok)

        liq = smc.get("liquidity") or []
        max_touches = max((x.get("touches") or 0) for x in liq) if liq else 0
        # con la tolerancia rota, forex agrupaba 100+ pivots en un EQH falso
        check("liquidez sin clusters degenerados", max_touches <= 8, f"max touches={max_touches}")
        rng_hi, rng_lo = float(df["high"].max()), float(df["low"].min())
        in_range = all(rng_lo - (rng_hi - rng_lo) <= x["price"] <= rng_hi + (rng_hi - rng_lo) for x in liq)
        check("liquidez dentro del rango del dato", in_range)

        levels = build_levels(df, fake_sessions())
        rounds = [lv for lv in levels.get("levels", []) if lv.get("kind") == "round"]
        check("niveles redondos generados", len(rounds) >= 3, f"n={len(rounds)}")
        if len(rounds) >= 2:
            prices = sorted(lv["price"] for lv in rounds)
            span = prices[-1] - prices[0]
            if name == "forex":
                check("paso redondo escala en forex", span <= 0.03, f"span={span:.4f}")
            elif name == "oro":
                check("paso redondo oro ~10 (igual que antes)", 15 <= span <= 50, f"span={span:.1f}")
            else:
                check("paso redondo escala en índices", 150 <= span <= 600, f"span={span:.1f}")

        last = float(df["close"].iloc[-1])
        spread = price * 3e-5
        quote = {"mid": last, "bid": last - spread / 2, "ask": last + spread / 2,
                 "spread": spread, "spread_points": round(spread / point), "time": int(df.index[-1].timestamp()),
                 "ny_time": "10:30"}
        config = {"contract_size": contract, "tick_size": point, "tick_value": 1.0,
                  "point": point, "spread_points": round(spread / point), "volume_min": 0.01,
                  "volume_step": 0.01, "volume_max": 100.0}
        try:
            a = build_analyst(smc, fake_sessions(), levels, quote, config, "5m", htf={})
            check("analista sin excepción", True, f"state={a.get('state')} conf={a.get('confidence')}")
            check("analista con disclaimer", "consejo" in (a.get("disclaimer") or ""))
        except Exception as e:  # noqa: BLE001
            check("analista sin excepción", False, str(e))

    print()
    if FAILS:
        print(f"FALLOS: {len(FAILS)} → {', '.join(FAILS)}")
        sys.exit(1)
    print("OK: motor multi-escala sin regresiones")


if __name__ == "__main__":
    main()
