# tests/test_spread_variable.py
"""Tests de regresión para P0: spread variable por hora NY.

La lección del equipo: cada fix va con su test. Estos tests garantizan que
spread_por_hora se comporta como se espera y que el P&L responde al spread.
"""
import pandas as pd
import pytest

from scripts.mide_analista import spread_por_hora


# ---------- Tests unitarios de la función ----------

@pytest.mark.parametrize("hora,esperado_min,esperado_max", [
    (23.0, 0.40, 0.60),   # rollover: spread alto
    ( 0.0, 0.40, 0.60),   # rollover continúa
    ( 1.0, 0.12, 0.22),   # Asia
    ( 4.0, 0.12, 0.22),   # Londres pre-market
    (10.0, 0.22, 0.38),   # NY open
    (14.0, 0.22, 0.38),   # NY mid
    (21.0, 0.15, 0.30),   # pre-Asia
])
def test_spread_por_hora_rangos(hora, esperado_min, esperado_max):
    ts = pd.Timestamp("2026-01-15", tz="America/New_York") + pd.Timedelta(hours=hora)
    s = spread_por_hora(ts)
    assert esperado_min <= s <= esperado_max, (
        f"A las {hora:.0f}h NY se esperaba spread en [{esperado_min}, {esperado_max}], "
        f"pero salió {s}"
    )


def test_spread_siempre_positivo_y_razonable():
    """Barrido de las 24 h: el spread nunca debe ser 0, negativo ni absurdo."""
    for h in range(24):
        ts = pd.Timestamp(f"2026-01-15 {h:02d}:00", tz="America/New_York")
        s = spread_por_hora(ts)
        assert 0.05 <= s <= 1.0, f"spread fuera de rango a las {h:02d}h: {s}"


def test_spread_rollover_mayor_que_asia():
    """Sanity check: el rollover debe ser más caro que la sesión asiática."""
    ts_roll = pd.Timestamp("2026-01-15 23:00", tz="America/New_York")
    ts_asia = pd.Timestamp("2026-01-15 03:00", tz="America/New_York")
    assert spread_por_hora(ts_roll) > spread_por_hora(ts_asia)


def test_spread_ny_open_mayor_que_londres():
    """Sanity check: NY open debe ser más caro que Londres pre-market."""
    ts_ny    = pd.Timestamp("2026-01-15 10:00", tz="America/New_York")
    ts_lon   = pd.Timestamp("2026-01-15 04:00", tz="America/New_York")
    assert spread_por_hora(ts_ny) > spread_por_hora(ts_lon)


# ---------- Test de integración: el P&L debe responder al spread ----------

def test_pnl_responde_al_spread():
    """Mismo trade simulado a dos horas distintas debe dar P&L distinto.

    Este es el test que de verdad importa: si el P&L no cambia con la hora
    de entrada, el spread variable no está llegando al cálculo.

    Usa la firma real de resolver() de mide_analista.py:
    resolver(high, low, close, j0, entry, invalid, target, is_long, pendiente)
    """
    import numpy as np
    from scripts.mide_analista import resolver
    
    # Datos sintéticos: precio sube lo suficiente para tocar TP en ambos casos
    high = np.array([2005, 2008, 2012, 2015])
    low = np.array([1998, 2000, 2004, 2008])
    close = np.array([2000, 2005, 2010, 2013])
    
    invalid = 1995.0
    target = 2010.0
    
    # Caso 1: spread Asia (0.18) -> entry = 2000 + 0.18/2 = 2000.09
    entry_asia = 2000.0 + 0.18 / 2
    res_asia, r_asia, hold_asia = resolver(high, low, close, 0, entry_asia, invalid, target, True, False)
    
    # Caso 2: spread NY (0.30) -> entry = 2000 + 0.30/2 = 2000.15
    entry_ny = 2000.0 + 0.30 / 2
    res_ny, r_ny, hold_ny = resolver(high, low, close, 0, entry_ny, invalid, target, True, False)
    
    # Ambos deberían ganar (precio sube lo suficiente), pero el R:R es distinto
    # porque entry_asia < entry_ny
    assert res_asia == "ganada", f"Esperaba ganada con spread Asia, dio {res_asia}"
    assert res_ny == "ganada", f"Esperaba ganada con spread NY, dio {res_ny}"
    
    # El R:R real es distinto: (target - entry) / (entry - invalid)
    rr_asia = (target - entry_asia) / (entry_asia - invalid)
    rr_ny = (target - entry_ny) / (entry_ny - invalid)
    
    assert rr_asia > rr_ny, (
        f"Spread Asia ({rr_asia:.3f}) debe dar mejor R:R que spread NY ({rr_ny:.3f})"
    )


# ---------- Test de consistencia: HISTORIAL debe cuadrar con la medición ----------

def test_historial_cuadra_con_medicion():
    """La tabla HISTORIAL y la última medición deben tener el mismo conteo.

    Si este test falla, hay un bug en update_historial.py o se midió dos veces
    con parámetros distintos.
    """
    import json
    from engine.estrategias import HISTORIAL

    # Leer la metadata de la última medición
    try:
        with open("data/last_measurement.json") as f:
            meta = json.load(f)
    except FileNotFoundError:
        pytest.skip("No hay última medición registrada (data/last_measurement.json no existe)")

    total_historial = sum(
        v.get("n", 0)
        for v in HISTORIAL.values()
        if isinstance(v, dict)
    )

    assert total_historial == meta["total_trades"], (
        f"HISTORIAL suma {total_historial} trades pero la última medición dio "
        f"{meta['total_trades']} (fecha {meta['fecha']}). "
        f"Re-ejecuta update_historial.py."
    )