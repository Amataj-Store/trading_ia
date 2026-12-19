# -*- coding: utf-8 -*-
"""Regresión P1.2: factores binarios de confluencia y umbral mínimo MIN_FACTORES."""
from __future__ import annotations

import numpy as np
import pandas as pd

from engine.analyst import FACTORES_CONFLUENCIA, MIN_FACTORES, build_analyst
from engine.smc import compute_smc

CONFIG = {"contract_size": 100, "tick_size": 0.01, "tick_value": 0.1, "point": 0.01, "spread_points": 14}
CLAVES = [
    "estructura_alineada", "ob_fresco", "fvg_abierto", "liquidez_barrida",
    "momentum_rsi", "atr_favorable", "htf_a_favor",
]
HTF_UP = {
    "15m": {"bias": "alcista", "score": 4, "structure": "HH/HL"},
    "1h": {"bias": "alcista", "score": 4, "structure": "HH/HL"},
    "4h": {"bias": "alcista", "score": 4, "structure": "HH/HL"},
}


def _sesion(activa: bool = True) -> dict:
    return {
        "active": {"key": "ny", "name": "Nueva York", "remaining_min": 90, "high": 3720, "low": 3690} if activa else None,
        "upcoming": [],
        "box": {"high": 3718, "low": 3698, "date": "2026-12-11"},
    }


def _smc(price: float = 3700.0, **over) -> dict:
    base = {
        "bias": "alcista", "atr": 4.0, "price": price, "structure": "HH/HL",
        "rsi": 60.0,
        "ema50": price - 1, "ema200": price - 2,
        "events": [{"type": "BOS", "dir": "up", "level": price - 8, "strength": 1.2, "time": 1796950000}],
        "swings": [{"type": "low", "price": price - 7, "time": 1796940000},
                   {"type": "high", "price": price + 9, "time": 1796945000}],
        "orderBlocks": [{"dir": "bull", "top": price + 2, "bottom": price - 4, "status": "fresca",
                         "strength": 1.4, "event_type": "BOS"}],
        "fvgs": [{"dir": "bull", "top": price + 5, "bottom": price - 2, "status": "fresca", "strength": 1.2}],
        "sweeps": [{"type": "low", "dir": "up", "level": price - 6, "time": 1796948000}],
        "liquidity": [{"type": "EQL", "price": price - 12}, {"type": "EQH", "price": price + 14}],
        "premiumDiscount": {"high": price + 40, "low": price - 40, "eq": price, "pos": 0.42},
    }
    base.update(over)
    return base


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


def _analyst(smc=None, sesion=None, htf=None, min_factores=0) -> dict:
    return build_analyst(
        smc or _smc(), sesion or _sesion(), _niveles(), _quote(),
        CONFIG, "5m", htf=HTF_UP if htf is None else htf, min_factores=min_factores,
    )


def test_lista_cerrada_de_factores_y_conteo():
    a = _analyst()
    conf = a["confluence"]
    claves = [f["key"] for f in conf["factors"]]
    assert claves == CLAVES
    assert tuple(k for k, _ in FACTORES_CONFLUENCIA) == tuple(CLAVES)
    assert conf["count"] == 7
    assert all(f["active"] for f in conf["factors"])
    assert conf["required"] == 0
    assert a["tradeable"] is True

    # Cada condición apaga su factor y baja el conteo
    sin_rsi = _analyst(smc=_smc(rsi=50.0))
    assert not next(f for f in sin_rsi["confluence"]["factors"] if f["key"] == "momentum_rsi")["active"]
    assert sin_rsi["confluence"]["count"] == 6

    sin_sweep = _analyst(smc=_smc(sweeps=[]))
    assert not next(f for f in sin_sweep["confluence"]["factors"] if f["key"] == "liquidez_barrida")["active"]
    assert sin_sweep["confluence"]["count"] == 6

    sin_fvg = _analyst(smc=_smc(fvgs=[]))
    assert not next(f for f in sin_fvg["confluence"]["factors"] if f["key"] == "fvg_abierto")["active"]
    assert sin_fvg["confluence"]["count"] == 6

    # La sesión ya NO es factor (P1.2.0 retira la regresión blanda de P0) ni cambia el conteo
    fuera = _analyst(sesion=_sesion(activa=False))
    assert "sesion_activa" not in [f["key"] for f in fuera["confluence"]["factors"]]
    assert fuera["confluence"]["count"] == 7


def test_umbral_minimo_gatea_tradeable_sin_cambiar_el_plan():
    a_ok = _analyst(min_factores=7)
    a_no = _analyst(min_factores=8)
    assert a_ok["tradeable"] is True
    assert a_ok["state"] == "listo"
    assert a_no["tradeable"] is False
    assert a_no["state"] == "esperar"
    assert any("Confluencia insuficiente: 7 de 7 factores activos (mínimo 8)" in w for w in a_no["warnings"])
    for k in ("direction", "entry", "invalid", "target", "rr", "confidence"):
        assert a_ok[k] == a_no[k], k


def test_umbral_bloquea_si_faltan_factores():
    # Apagamos RSI, FVG, HTF y sesión -> quedan 4 activos (setup validado)
    smc = _smc(rsi=50.0, fvgs=[])
    a = _analyst(smc=smc, sesion=_sesion(activa=False), htf={}, min_factores=4)
    assert a["confluence"]["count"] == 4
    assert a["tradeable"] is True

    b = _analyst(smc=smc, sesion=_sesion(activa=False), htf={}, min_factores=5)
    assert b["confluence"]["count"] == 4
    assert b["tradeable"] is False
    assert b["state"] == "esperar"
    assert any("Confluencia insuficiente: 4 de 7 factores activos (mínimo 5)" in w for w in b["warnings"])


def test_sesion_no_es_factor_ni_bloquea_fuera_de_ventana():
    # Fuera de Londres/NY, con los 7 factores, el analista da dirección y plan igual
    a = _analyst(sesion=_sesion(activa=False), min_factores=MIN_FACTORES)
    assert a["confluence"]["count"] == 7
    assert "sesion_activa" not in [f["key"] for f in a["confluence"]["factors"]]
    assert a["direction"] == "long"
    assert a["state"] == "listo"
    assert a["entry"] is not None and a["invalid"] is not None and a["target"] is not None
    assert a["tradeable"] is True


def test_min_factores_calibrado_con_rr_real():
    # P1.2.2: 7 factores, N=3 recalibrado con R:R real sobre el snapshot congelado
    # (592 trades, WR 69.09%, R medio 1.044 vs base 625 / 68.48% / 1.020).
    # Ver KNOWN_ISSUES.md punto 7.
    assert MIN_FACTORES == 3
    assert len(FACTORES_CONFLUENCIA) == 7


def _serie_5m(n: int = 420) -> pd.DataFrame:
    rng = np.random.default_rng(11)
    k = np.arange(n)
    base = 2000.0 + 0.12 * k + rng.normal(0.0, 0.2, n)
    o = np.r_[base[0], base[:-1]]
    h = np.maximum(o, base) + 0.5
    l = np.minimum(o, base) - 0.5
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": base},
                        index=pd.date_range("2026-01-01", periods=n, freq="5min", tz="UTC"))


def test_rsi_es_causal_y_esta_en_smc():
    df = _serie_5m()
    i = 400
    ventana = df.iloc[i - 300:i + 1]
    a = compute_smc(ventana, swing=5, max_bars=700)
    df_fut = df.copy()
    df_fut.iloc[i + 1:] *= 10.0
    b = compute_smc(df_fut.iloc[i - 300:i + 1], swing=5, max_bars=700)
    assert "rsi" in a and a["rsi"] is not None
    assert 0.0 <= a["rsi"] <= 100.0
    assert a["rsi"] == b["rsi"]

    # Series monótonas: RSI en extremos; plana: 50
    up = pd.DataFrame({"open": np.arange(100.0), "high": np.arange(100.0) + 1,
                       "low": np.arange(100.0) - 1, "close": np.arange(100.0)},
                      index=pd.date_range("2026-01-01", periods=100, freq="5min", tz="UTC"))
    down = up.copy()
    down[["open", "high", "low", "close"]] = 200.0 - up[["open", "high", "low", "close"]].to_numpy()
    flat = pd.DataFrame({"open": np.full(100, 100.0), "high": np.full(100, 101.0),
                         "low": np.full(100, 99.0), "close": np.full(100, 100.0)},
                        index=up.index)
    assert compute_smc(up, swing=5, max_bars=700)["rsi"] == 100.0
    assert compute_smc(down, swing=5, max_bars=700)["rsi"] == 0.0
    assert compute_smc(flat, swing=5, max_bars=700)["rsi"] == 50.0
