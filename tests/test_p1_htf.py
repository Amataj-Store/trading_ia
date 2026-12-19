# -*- coding: utf-8 -*-
"""Tests de regresión P1.1: HTF determinista, convención A (sin look-ahead)
y snapshot congelado para mediciones reproducibles.
"""
import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from engine.smc import compute_smc
from scripts import mide_analista as mide


def _df_sintetico(dias: int = 45, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = dias * 288
    idx = pd.date_range("2026-01-01", periods=n, freq="5min", tz="UTC")
    base = 2000.0 + np.linspace(0.0, 150.0, n) + 8.0 * np.sin(np.arange(n) / 30.0)
    base = base + np.cumsum(rng.normal(0.0, 0.2, n))
    op = base + rng.normal(0.0, 0.2, n)
    cl = base + rng.normal(0.0, 0.2, n)
    hi = np.maximum(op, cl) + np.abs(rng.normal(0.0, 0.6, n))
    lo = np.minimum(op, cl) - np.abs(rng.normal(0.0, 0.6, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": cl}, index=idx)


def _htf_referencia_servidor(df5: pd.DataFrame) -> dict:
    """Misma lógica que server.htf_snapshot (swing=3, max_bars=600)."""
    out = {}
    for name, rule in (("15m", "15min"), ("1h", "1h"), ("4h", "4h")):
        d = df5.resample(rule, label="left", closed="left", origin="start_day").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}
        )
        d = d.dropna(subset=["open", "high", "low", "close"])
        s = compute_smc(d.tail(600), swing=3, max_bars=600)
        out[name] = {
            "bias": s.get("bias"),
            "score": float(s.get("score") or 0.0),
            "structure": s.get("structure"),
        }
    return out


def test_htf_convencion_a_solo_usa_velas_cerradas():
    """A las 10:15 UTC, la vela 1h 10:00-11:00 NO está cerrada; la última es 09:00-10:00."""
    df = _df_sintetico()
    data = mide.precompute_htf(df)
    dt = pd.Timestamp("2026-01-20 10:15", tz="UTC")

    esperado = {
        "15m": pd.Timestamp("2026-01-20 10:00", tz="UTC"),
        "1h": pd.Timestamp("2026-01-20 09:00", tz="UTC"),
        "4h": pd.Timestamp("2026-01-20 04:00", tz="UTC"),
    }
    for tf, ultima in esperado.items():
        ct = data[tf]["close_time"]
        n = int(ct.searchsorted(dt, side="right"))
        assert n > 0
        assert ct[n - 1] <= dt
        assert data[tf]["bars"].index[n - 1] == ultima

    # El sesgo devuelto no puede depender del bucket aún abierto
    htf = mide.get_htf_at(data, dt)
    assert htf["15m"]["structure"] != "sin datos"
    assert set(htf) == {"15m", "1h", "4h"}


def test_htf_no_lookahead_futuro_alterado():
    """Alterar velas futuras (incluidas las del bucket HTF en curso) no cambia el HTF."""
    df = _df_sintetico()
    dt = pd.Timestamp("2026-01-20 10:15", tz="UTC")
    h1 = mide.build_htf_snapshot(df, dt)

    df2 = df.copy()
    fut = df2.index >= dt  # incluye el resto del bucket 1h 10:00-11:00 y del 4h 08:00-12:00
    df2.loc[fut, ["open", "high", "low", "close"]] *= 10.0
    h2 = mide.build_htf_snapshot(df2, dt)

    assert h1 == h2


def test_htf_paridad_con_servidor_en_frontera_de_vela():
    """En una frontera de vela HTF, la convención A coincide con server.htf_snapshot."""
    df = _df_sintetico()
    dt = pd.Timestamp("2026-01-25 12:00", tz="UTC")
    htf = mide.build_htf_snapshot(df, dt)
    ref = _htf_referencia_servidor(df[df.index < dt])

    for tf in ("15m", "1h", "4h"):
        assert htf[tf]["bias"] == ref[tf]["bias"], tf
        assert abs(htf[tf]["score"] - ref[tf]["score"]) < 1e-9, tf
        assert htf[tf]["structure"] == ref[tf]["structure"], tf
    # El escenario sintético debe producir algún sesgo real, no todo neutral
    assert any(htf[tf]["bias"] != "neutral" for tf in htf)


def test_htf_cache_es_consistente():
    """La caché por número de velas cerradas no altera el resultado."""
    df = _df_sintetico(dias=20)
    data = mide.precompute_htf(df)
    for dt in (
        pd.Timestamp("2026-01-15 10:15", tz="UTC"),
        pd.Timestamp("2026-01-15 10:15", tz="UTC"),
        pd.Timestamp("2026-01-15 11:00", tz="UTC"),
        pd.Timestamp("2026-01-15 10:45", tz="UTC"),  # vuelve atrás: debe recalcular
    ):
        h = mide.get_htf_at(data, dt)
        fresca = mide.build_htf_snapshot(df, dt)
        assert h == fresca


def test_snapshot_congelado_coincide_metadata_y_carga_es_reproducible():
    """El snapshot congelado existe, su sha256 cuadra y cargar() es determinista."""
    if not mide.SNAPSHOT_PATH.exists():
        pytest.skip("No hay snapshot congelado (data/m5_recent_snapshot.pkl.gz)")
    meta = json.loads(mide.SNAPSHOT_META_PATH.read_text(encoding="utf-8"))
    h = hashlib.sha256(mide.SNAPSHOT_PATH.read_bytes()).hexdigest()
    assert h == meta["sha256"]
    assert meta["rows"] > 0

    df1 = mide.cargar()
    df2 = mide.cargar()
    assert df1.index.equals(df2.index)
    assert df1["close"].equals(df2["close"])
    # La última vela debe ser la del snapshot congelado, no la de MT5 en vivo
    assert df1.index[-1] == pd.Timestamp(meta["end"])
    assert len(df1[df1.index >= df1.index[-1] - pd.Timedelta(days=30 * 12)]) > 60000
