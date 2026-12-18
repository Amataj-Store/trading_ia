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

    Ajusta los imports/argumentos a la firma real de tu función de simulación.
    """
    # Placeholder: sustituye por la llamada real.
    # La idea es ejecutar el mismo trade con entry_ts en rollover vs en Asia
    # y comprobar que el P&L difiere en la dirección esperada
    # (rollover más caro => P&L peor).
    pytest.skip("Sustituir por la llamada real a la función de simulación de mide_analista.py")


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