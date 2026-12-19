# -*- coding: utf-8 -*-
"""Regresión: update_historial reemplaza el bloque completo sin duplicar filas."""
import json
from pathlib import Path

from engine.update_historial import update_historial

ROOT = Path(__file__).resolve().parent.parent


def test_update_historial_idempotente_y_sin_duplicados(tmp_path):
    estrategias = tmp_path / "estrategias.py"
    estrategias.write_text((ROOT / "engine" / "estrategias.py").read_text(encoding="utf-8"), encoding="utf-8")
    metadata = tmp_path / "last_measurement.json"

    datos = {
        "Setup A": {"n": 10, "win": 60.0, "r": 0.2, "rr": 2.0, "be": 33.3},
        "Setup B": {"n": 5, "win": 80.0, "r": 0.6, "rr": 1.5, "be": 40.0},
    }
    params = {"meses": 12, "paso": 8}
    extra = {"htf": "convención A (test)"}

    update_historial(datos, "2026-01-01 a 2026-12-31", params, extra_meta=extra,
                     strategies_path=estrategias, metadata_path=metadata)
    primero = estrategias.read_text(encoding="utf-8")

    ns = {}
    exec(compile(primero, str(estrategias), "exec"), ns)
    assert ns["HISTORIAL"] == {
        "Setup A": {"n": 10, "win": 60.0, "r": 0.2, "rr": 2.0, "be": 33.3},
        "Setup B": {"n": 5, "win": 80.0, "r": 0.6, "rr": 1.5, "be": 40.0},
    }
    assert primero.count("HISTORIAL: dict[str, dict] = {") == 1

    meta = json.loads(metadata.read_text(encoding="utf-8"))
    assert meta["total_trades"] == 15
    assert meta["params"] == params
    assert meta["htf"] == extra["htf"]

    # Segunda ejecución con los mismos datos: contenido idéntico (idempotente)
    update_historial(datos, "2026-01-01 a 2026-12-31", params, extra_meta=extra,
                     strategies_path=estrategias, metadata_path=metadata)
    assert estrategias.read_text(encoding="utf-8") == primero
