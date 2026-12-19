# -*- coding: utf-8 -*-
"""Tests sintéticos P1.1: causalidad de compute_smc y las 4 hipótesis del uso de HTF.

Cada test aísla una posible causa de que el HTF pareciera filtrar los mejores trades:
1) signo del sesgo, 2) dirección de la penalización, 3) pesos del voto, 4) look-ahead.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engine.analyst import _side_of, build_analyst
from engine.smc import compute_smc
from scripts import mide_analista as mide


# ------------------------------------------------------------------ series sintéticas
def _zigzag(ciclos: int = 12, up: bool = True, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    parts: list[np.ndarray] = []
    price = 2000.0
    s = 1 if up else -1
    for _ in range(ciclos):
        seg = price + s * 0.4 * np.arange(1, 21)
        parts.append(seg)
        price = seg[-1]
        seg = price - s * 0.25 * np.arange(1, 9)
        parts.append(seg)
        price = seg[-1]
    c = np.concatenate(parts) + rng.normal(0.0, 0.04, ciclos * 28)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + 0.3
    l = np.minimum(o, c) - 0.3
    idx = pd.date_range("2026-01-01", periods=len(c), freq="5min", tz="UTC")
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


# ------------------------------------------------------------------ helpers analista
CONFIG = {"contract_size": 100, "tick_size": 0.01, "tick_value": 0.1, "point": 0.01, "spread_points": 14}


def _sesion(key: str = "ny"):
    return {
        "active": {"key": key, "name": "Nueva York" if key == "ny" else "Londres", "remaining_min": 90,
                   "high": 3720, "low": 3690},
        "upcoming": [],
        "box": {"high": 3718, "low": 3698, "date": "2026-12-11"},
    }


def _smc_alcista(price: float = 3700.0) -> dict:
    return {
        "bias": "alcista", "atr": 4.0, "price": price, "structure": "HH/HL",
        "ema50": price - 1, "ema200": price - 2,
        "events": [{"type": "BOS", "dir": "up", "level": price - 8, "strength": 1.2, "time": 1796950000}],
        "swings": [{"type": "low", "price": price - 7, "time": 1796940000},
                   {"type": "high", "price": price + 9, "time": 1796945000}],
        "orderBlocks": [{"dir": "bull", "top": price + 2, "bottom": price - 4, "status": "fresca",
                         "strength": 1.4, "event_type": "BOS"}],
        "fvgs": [], "sweeps": [{"type": "low", "dir": "up", "level": price - 6, "time": 1796947000}],
        "liquidity": [{"type": "EQL", "price": price - 12}, {"type": "EQH", "price": price + 14}],
        "premiumDiscount": {"high": price + 40, "low": price - 40, "eq": price, "pos": 0.42},
    }


def _niveles(price: float = 3700.0) -> dict:
    return {"levels": [
        {"label": "Máximo del día", "price": price + 40, "kind": "day"},
        {"label": "PDH", "price": price + 24, "kind": "pdh"},
        {"label": "Caja NY · máximo", "price": price + 12, "kind": "box"},
        {"label": "Redondo", "price": round(price / 10) * 10, "kind": "round"},
        {"label": "Caja NY · mínimo", "price": price - 12, "kind": "box"},
        {"label": "PDL", "price": price - 24, "kind": "pdl"},
        {"label": "Mínimo del día", "price": price - 40, "kind": "day"},
    ]}


def _quote(price: float = 3700.0) -> dict:
    return {"mid": price, "bid": price - 0.07, "ask": price + 0.07, "spread": 0.14,
            "spread_points": 14, "time": 1796950000, "ny_time": "10:30"}


def _analyst(htf: dict) -> dict:
    return build_analyst(_smc_alcista(), _sesion("ny"), _niveles(), _quote(), CONFIG, "5m", htf=htf)


def _htf(*, d15: str | None = None, d1h: str | None = None, d4h: str | None = None) -> dict:
    out = {}
    for tf, bias in (("15m", d15), ("1h", d1h), ("4h", d4h)):
        if bias is not None:
            out[tf] = {"bias": bias, "score": 4, "structure": "HH/HL"}
    return out


# ------------------------------------------------------------------ 5. compute_smc causal
def test_compute_smc_es_causal_si_el_caller_trunca_en_la_vela_actual():
    """La ventana del backtest (df.iloc[i-WARMUP:i+1]) no depende de velas futuras.

    compute_smc escanea hasta el final del frame que recibe (_zone_status, _find_pivots,
    swings, FVG): por eso el caller DEBE truncar. Este test fija ambas mitades.
    """
    df = _zigzag(ciclos=26)
    i = 710
    w = df.iloc[i - mide.WARMUP:i + 1]
    assert w.index[-1] == df.index[i]
    assert len(w) == mide.WARMUP + 1

    df_fut = df.copy()
    df_fut.iloc[i + 1:] *= 10.0

    # Ventana truncada en i: idéntica aunque el futuro se multiplique por 10
    a = compute_smc(w, swing=5, max_bars=mide.WARMUP)
    b = compute_smc(df_fut.iloc[i - mide.WARMUP:i + 1], swing=5, max_bars=mide.WARMUP)
    assert a == b

    # Documenta la condición: sobre el frame completo (sin truncar) el futuro SÍ influye
    full_a = compute_smc(df, swing=5, max_bars=mide.WARMUP)
    full_b = compute_smc(df_fut, swing=5, max_bars=mide.WARMUP)
    assert full_a != full_b


def test_compute_smc_htf_solo_velas_cerradas_no_cambia_con_futuro():
    """El frame HTF que usa get_htf_at termina en la última vela cerrada (<= decision_time)."""
    df = _zigzag()
    htf = mide.build_htf_snapshot(df, pd.Timestamp("2026-01-05 10:15", tz="UTC"))
    df_fut = df.copy()
    df_fut[df_fut.index >= pd.Timestamp("2026-01-05 10:15", tz="UTC")] *= 10.0
    htf_fut = mide.build_htf_snapshot(df_fut, pd.Timestamp("2026-01-05 10:15", tz="UTC"))
    assert htf == htf_fut
    assert any(v["bias"] != "neutral" for v in htf.values())


# ------------------------------------------------------------------ 1. signo del sesgo
def test_signo_del_sesgo_alcista_es_long_y_bajista_es_short():
    up = compute_smc(_zigzag(up=True), swing=5, max_bars=700)
    down = compute_smc(_zigzag(up=False), swing=5, max_bars=700)

    assert up["score"] > 0 and "alcista" in up["bias"]
    assert _side_of(up["bias"]) == "long"
    assert up["trend"] == 1

    assert down["score"] < 0 and "bajista" in down["bias"]
    assert _side_of(down["bias"]) == "short"
    assert down["trend"] == -1


# ------------------------------------------------------------------ 2. penalización
def test_htf_a_favor_sube_confianza_y_en_contra_la_baja():
    up = _htf(d15="sesgo alcista", d1h="alcista", d4h="alcista")
    down = _htf(d15="sesgo bajista", d1h="bajista", d4h="bajista")
    a_up = _analyst(up)
    a_mix = _analyst({})
    a_down = _analyst(down)

    assert a_up["htf"]["alignment"] == "a favor"
    assert a_mix["htf"]["alignment"] == "mixto"
    assert a_down["htf"]["alignment"] == "en contra"

    assert a_up["confidence"] > a_mix["confidence"] > a_down["confidence"]
    assert a_up["direction"] == a_down["direction"] == "long"

    # La señal/plan no cambia por HTF: solo confianza, avisos y tradeable
    for k in ("state", "entry", "invalid", "target", "rr"):
        assert a_up[k] == a_mix[k] == a_down[k], k
    assert a_up["setup"]["name"] == a_mix["setup"]["name"] == a_down["setup"]["name"]
    assert not any("Temporalidades mayores en contra" in w for w in a_up["warnings"])
    assert any("Temporalidades mayores en contra" in w for w in a_down["warnings"])


# ------------------------------------------------------------------ 3. pesos y umbral
@pytest.mark.parametrize(
    "htf_kwargs, vote_esperado, dir_esperado",
    [
        ({"d15": "alcista"}, 1, None),                                    # 15m solo pesa 1 < 2
        ({"d15": "alcista", "d1h": "alcista"}, 3, "long"),                # 15m(1)+1h(2)
        ({"d15": "alcista", "d1h": "bajista"}, -1, None),                 # 1-2
        ({"d15": "bajista", "d1h": "alcista", "d4h": "alcista"}, 3, "long"),  # -1+2+2
        ({"d15": "alcista", "d1h": "alcista", "d4h": "bajista"}, 1, None),    # 1+2-2
        ({"d15": "bajista", "d4h": "bajista"}, -3, "short"),              # 1h ausente, -1-2
        ({"d1h": "bajista", "d4h": "bajista"}, -4, "short"),              # -2-2
    ],
)
def test_voto_ponderado_15m_1h_4h_y_umbral(htf_kwargs, vote_esperado, dir_esperado):
    a = _analyst(_htf(**htf_kwargs))
    assert a["htf"]["vote"] == vote_esperado
    assert a["htf"]["direction"] == dir_esperado
    if dir_esperado == "long":
        assert a["htf"]["alignment"] == "a favor"
    elif dir_esperado == "short":
        assert a["htf"]["alignment"] == "en contra"
    else:
        assert a["htf"]["alignment"] == "mixto"
