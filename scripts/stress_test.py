# -*- coding: utf-8 -*-
"""Stress test: casos límite del pipeline analyst/smc/sessions/levels/fractal.
Uso: python scripts/stress_test.py  (sale con código 1 si algo crashea)
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from engine.analyst import build_analyst
from engine.fractal import detect_fractal, ny_box
from engine.levels import build_levels
from engine.sessions import build_sessions
from engine.smc import compute_smc

FAILS = []


def mk_df(n=300, base=2000.0, seed=7, vol=3.0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-05", periods=n, freq="5min", tz="UTC")
    steps = rng.normal(0, vol, n).cumsum()
    close = base + steps
    high = close + np.abs(rng.normal(0, vol / 2, n))
    low = close - np.abs(rng.normal(0, vol / 2, n))
    opn = close + rng.normal(0, vol / 4, n)
    return pd.DataFrame({"open": opn, "high": high, "low": low, "close": close, "volume": 100.0}, index=idx)


def quote_of(df, spread=0.14):
    return {"symbol": "XAUUSD", "mid": float(df["close"].iloc[-1]), "bid": float(df["close"].iloc[-1]) - spread / 2,
            "ask": float(df["close"].iloc[-1]) + spread / 2, "spread": spread, "spread_points": 14,
            "time": int(df.index[-1].timestamp()), "ny_time": "10:30"}


CONFIG = {"contract_size": 100.0, "tick_size": 0.01, "tick_value": 1.0, "point": 0.01, "spread_points": 14}


def check(name, fn):
    try:
        fn()
        print(f"  [PASS] {name}")
    except Exception as e:
        FAILS.append((name, e))
        print(f"  [FAIL] {name}: {type(e).__name__}: {e}")
        traceback.print_exc(limit=3)


def full_pipeline(df, htf=None, q=None):
    smc = compute_smc(df, swing=5, max_bars=1600)
    ses = build_sessions(df)
    lv = build_levels(df, ses)
    qu = q or quote_of(df)
    return build_analyst(smc, ses, lv, qu, CONFIG, "5m", htf=htf)


print("== STRESS: compute_smc ==")
check("datos normales", lambda: compute_smc(mk_df(500)))
check("30 velas (minimo)", lambda: compute_smc(mk_df(31)))
check("29 velas (< min)", lambda: compute_smc(mk_df(29)))
check("precios planos", lambda: compute_smc(mk_df(200, vol=0.0)))
check("volatilidad extrema", lambda: compute_smc(mk_df(300, vol=500.0)))
check("tendencia fuerte up", lambda: compute_smc(mk_df(400, vol=1.0)).get("bias"))
check("1 vela", lambda: compute_smc(mk_df(1)))
check("df vacio", lambda: compute_smc(pd.DataFrame(columns=["open", "high", "low", "close"])))

# NaN dentro de OHLC (no filtrado upstream si viene del pkl)
df_nan = mk_df(300)
df_nan.iloc[150, df_nan.columns.get_loc("high")] = np.nan
check("NaN en high", lambda: compute_smc(df_nan))
df_nan2 = mk_df(400)
for i in (100, 150, 200, 250, 300):
    df_nan2.iloc[i, df_nan2.columns.get_loc("high")] = np.nan
    df_nan2.iloc[i, df_nan2.columns.get_loc("low")] = np.nan
check("NaN multiple en OHLC", lambda: compute_smc(df_nan2))

# gap gigante (finde)
df_gap = mk_df(300)
new_idx = df_gap.index[:150].append(df_gap.index[150:] + pd.Timedelta(days=3))
df_gap.index = new_idx
check("gap de 3 dias", lambda: compute_smc(df_gap))

# indice sin tz
df_notz = mk_df(300)
df_notz.index = df_notz.index.tz_localize(None)
check("indice sin timezone", lambda: compute_smc(df_notz))

print("== STRESS: build_analyst ==")
for seed in range(1, 13):
    check(f"pipeline seed {seed}", lambda s=seed: full_pipeline(mk_df(600, seed=s)))

# htf con sesgos
htf_up = {"15m": {"bias": "alcista"}, "1h": {"bias": "alcista"}, "4h": {"bias": "alcista"}}
check("pipeline htf up", lambda: full_pipeline(mk_df(600), htf=htf_up))

# quote sin time
df = mk_df(600)
q = quote_of(df)
q2 = {k: v for k, v in q.items() if k != "time"}
check("quote sin time", lambda: full_pipeline(df, q=q2))

# quote mid None (fuera de horario)
q3 = {"symbol": "XAUUSD", "mid": None, "bid": None, "ask": None, "spread": None, "time": int(df.index[-1].timestamp()), "ny_time": "10:30"}
check("quote mid None", lambda: full_pipeline(df, q=q3))

# sesiones/levels con df corto
check("sessions df corto", lambda: build_sessions(mk_df(50)))
check("levels df corto", lambda: build_levels(mk_df(50), build_sessions(mk_df(50))))

# fractal y ny_box
check("detect_fractal", lambda: detect_fractal(mk_df(400)))
check("ny_box", lambda: ny_box(mk_df(2000)))

print("== STRESS: neutral branch (side_plan) ==")
# forzar neutral: ruido puro
rng = np.random.default_rng(3)
n = 800
idx = pd.date_range("2026-01-05", periods=n, freq="5min", tz="UTC")
close = 2000 + rng.normal(0, 1, n).cumsum()
high = close + np.abs(rng.normal(0, 1, n))
low = close - np.abs(rng.normal(0, 1, n))
df_flat = pd.DataFrame({"open": close, "high": high, "low": low, "close": close, "volume": 100.0}, index=idx)
a = full_pipeline(df_flat)
check("neutral branch", lambda: full_pipeline(df_flat))

# day_high menor que el precio (datos raros)
q4 = dict(quote_of(df_flat))
q4["day_high"] = None
q4["day_low"] = None
smc = compute_smc(df_flat, swing=5)
ses = build_sessions(df_flat)
lv = build_levels(df_flat, ses)
check("quote sin day hi/lo", lambda: build_analyst(smc, ses, lv, q4, CONFIG, "5m"))

print()
if FAILS:
    print(f"*** {len(FAILS)} FALLOS ***")
    for name, e in FAILS:
        print(f"  - {name}: {type(e).__name__}: {e}")
    sys.exit(1)
print("OK: sin crashes")
