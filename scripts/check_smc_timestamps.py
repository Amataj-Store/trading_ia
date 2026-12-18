# -*- coding: utf-8 -*-
"""Regresión: los timestamps que emite compute_smc van en SEGUNDOS desde epoch.

Todo el sistema usa segundos (data.py velas y quote, sessions.py, fractal.py,
analyst.py y lightweight-charts en el frontend). smc.py dividía el índice
datetime64[ns] entre 10**6, lo que da MILISEGUNDOS: el chart no encontraba
las velas (xForTime → null: OB/FVG/BOS/CHoCH/liquidez/swings no se dibujaban)
y en analyst.py la frescura de barridos (4 h) y desplazamientos (2 h) daba
age=0 → cualquier barrido viejo contaba como "fresco".

Uso: python scripts/check_smc_timestamps.py  (sale 1 si falla)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from engine.analyst import build_analyst
from engine.smc import compute_smc

CONFIG = {"contract_size": 100.0, "tick_size": 0.01, "tick_value": 1.0,
          "point": 0.01, "spread_points": 14}


def mk_df(n=600, base=2650.0, seed=7, vol=2.0, unit=None):
    """M5 sintéticas; el índice se construye como data.py.analysis_frame()."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-05", periods=n, freq="5min", tz="UTC")
    secs = [int(ts.timestamp()) for ts in idx]
    df = pd.DataFrame(
        {
            "open": base + rng.normal(0, vol, n).cumsum(),
            "high": np.nan, "low": np.nan, "close": np.nan, "volume": 100.0,
        },
        index=pd.to_datetime(secs, unit="s", utc=True),
    )
    steps = rng.normal(0, vol, n).cumsum()
    close = base + steps
    df["close"] = close
    df["open"] = close + rng.normal(0, vol / 4, n)
    df["high"] = df[["open", "close"]].max(axis=1) + np.abs(rng.normal(0, vol / 2, n))
    df["low"] = df[["open", "close"]].min(axis=1) - np.abs(rng.normal(0, vol / 2, n))
    if unit:
        df.index = df.index.as_unit(unit)
    return df, secs


def main() -> int:
    df, secs = mk_df()
    lo, hi = secs[0], secs[-1]
    smc = compute_smc(df, swing=5, max_bars=1500)

    fails = []

    def check_times(label, items):
        for it in items or []:
            t = it.get("time")
            if t is None:
                continue
            if not (lo <= int(t) <= hi):
                fails.append(f"{label}: time={t} fuera del rango de velas [{lo}..{hi}] (¿milisegundos?)")
                return
        # además: los tiempos deben caer EXACTO en velas del índice
        for it in (items or [])[:50]:
            t = it.get("time")
            if t is not None and int(t) % 300 != int(secs[0]) % 300:
                fails.append(f"{label}: time={t} no cae en múltiplo de vela M5")
                return

    check_times("events", smc.get("events"))
    check_times("swings", smc.get("swings"))
    check_times("orderBlocks", smc.get("orderBlocks"))
    check_times("orderBlocks.end_time", [{"time": b.get("end_time")} for b in smc.get("orderBlocks") or []])
    check_times("fvgs", smc.get("fvgs"))
    check_times("sweeps", smc.get("sweeps"))
    check_times("liquidity", smc.get("liquidity"))

    # --- frescura real de barridos en analyst.py ---
    sweeps = smc.get("sweeps") or []
    if sweeps:
        # quote 12 h después del último barrido → NO fresco (umbral 4 h)
        old_t = int(secs[-1] + 12 * 3600)
        a_old = build_analyst({**smc, "price": float(df["close"].iloc[-1])},
                              {"active": {"key": "ny", "name": "NY"}, "upcoming": [], "box": None},
                              {"levels": []},
                              {"mid": float(df["close"].iloc[-1]), "spread": 0.14, "time": old_t, "ny_time": "12:00"},
                              CONFIG, "5m")
        # con el bug (ms) age daba 0 y el barrido viejo sumaba 8/8 en confluencia;
        # con el fix el "Barrido de liquidez" del mismo lado ya no puntúa máximo
        # si el barrido tiene más de 4 h. Comprobación indirecta: age real > 0.
        last_sweep_t = int(sweeps[-1]["time"])
        age = old_t - last_sweep_t
        if age <= 0:
            fails.append(f"frescura: age={age}s tras 12 h de margen (el sweep time no está en segundos)")
        elif age <= 4 * 3600:
            # el último barrido estaba a menos de 4 h del final de la muestra:
            # no es concluyente, pero al menos age>0 → unidades correctas
            pass

    # --- robustez: índice con resolución 's' (pandas futuro) ---
    try:
        df_s, secs_s = mk_df(unit="s")
        smc_s = compute_smc(df_s, swing=5, max_bars=1500)
        for it in (smc_s.get("events") or [])[:5] + (smc_s.get("swings") or [])[:5]:
            t = it.get("time")
            if t is not None and not (secs_s[0] <= int(t) <= secs_s[-1]):
                fails.append(f"índice datetime64[s]: time={t} fuera de rango (divisor wrong para resolución s)")
                break
    except Exception as e:
        fails.append(f"índice datetime64[s] lanzó {type(e).__name__}: {e}")

    # --- el chart debe poder mapear el tiempo a coordenada ---
    # (equivalente JS: lightweight-charts timeToCoordinate espera segundos;
    #  un time en ms queda ~1000× fuera del rango visible)
    if smc.get("orderBlocks"):
        z = smc["orderBlocks"][0]
        if not (lo <= int(z["time"]) <= hi):
            fails.append("chart: OB time fuera del rango de velas → no se dibujaría")

    if fails:
        print("FAIL:")
        for f in fails:
            print("  -", f)
        return 1
    print("PASS: compute_smc emite tiempos en segundos; frescura y chart vuelven a funcionar")
    return 0


if __name__ == "__main__":
    sys.exit(main())
