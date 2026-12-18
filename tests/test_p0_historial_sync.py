# tests/test_p0_historial_sync.py
"""Test de regresión: HISTORIAL debe coincidir con la última medición registrada.

Si falla: re-ejecuta mide_analista.py y update_historial.py.
"""
import json
import pytest
from engine.estrategias import HISTORIAL


def test_historial_cuadra_con_ultima_medicion():
    """HISTORIAL debe coincidir con la última medición registrada.
    
    Si falla: re-ejecuta mide_analista.py y update_historial.py.
    """
    try:
        with open("data/last_measurement.json") as f:
            meta = json.load(f)
    except FileNotFoundError:
        pytest.skip("No hay última medición registrada (data/last_measurement.json no existe)")
    
    total = sum(v.get("n", 0) for v in HISTORIAL.values() if isinstance(v, dict))
    assert total == meta["total_trades"], (
        f"HISTORIAL ({total}) != última medición ({meta['total_trades']}, "
        f"fecha {meta['fecha']}, params {meta['params']}). "
        f"Re-ejecuta update_historial.py."
    )


def test_historial_todos_setups_tienen_campos_requeridos():
    """Verifica que todos los setups en HISTORIAL tienen los campos requeridos."""
    required = {"n", "win", "r", "rr", "be"}
    for setup, data in HISTORIAL.items():
        missing = required - set(data.keys())
        assert not missing, f"Setup '{setup}' faltan campos: {missing}"


def test_historial_no_vacio():
    """HISTORIAL debe tener al menos un setup."""
    assert len(HISTORIAL) > 0, "HISTORIAL está vacío"


def test_metadata_tiene_campos_requeridos():
    """Verifica que la metadata tiene los campos requeridos."""
    try:
        with open("data/last_measurement.json") as f:
            meta = json.load(f)
    except FileNotFoundError:
        pytest.skip("No hay metadata (data/last_measurement.json no existe)")
    
    required = {"total_trades", "fecha", "params"}
    missing = required - set(meta.keys())
    assert not missing, f"Metadata faltan campos: {missing}"