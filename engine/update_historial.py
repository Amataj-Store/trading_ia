#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Actualiza HISTORIAL en estrategias.py con los nuevos datos medidos.

Versión idempotente y trazable:
- Reemplazo completo del bloque HISTORIAL (regex multilínea no codiciosa)
- Comentario y tabla derivados del mismo total
- Metadata con fecha, params, snapshot congelado y modo HTF
- Assert post-escritura (una sola sustitución y total coherente)
"""

import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STRATEGIES = Path(__file__).resolve().parent / "estrategias.py"
DEFAULT_METADATA = ROOT / "data" / "last_measurement.json"


def update_historial(
    nuevos_datos: dict,
    fecha_medicion: str,
    params: dict,
    extra_meta: dict | None = None,
    strategies_path: Path | None = DEFAULT_STRATEGIES,
    metadata_path: Path | None = DEFAULT_METADATA,
):
    """Reemplaza HISTORIAL completo con los nuevos datos.

    Args:
        nuevos_datos: {setup: {"n": int, "win": float, "r": float, "rr": float, "be": float}}
        fecha_medicion: texto de la ventana medida (p.ej. "2025-12-23 a 2026-12-18")
        params: {"meses": int, "paso": int}
        extra_meta: campos extra de trazabilidad (snapshot, HTF...)
        strategies_path: ruta de estrategias.py (los tests usan una copia temporal)
        metadata_path: ruta de last_measurement.json
    """
    required = {"n", "win", "r", "rr", "be"}
    for setup, d in nuevos_datos.items():
        missing = required - set(d.keys())
        if missing:
            raise ValueError(f"Setup '{setup}' faltan campos: {missing}")

    total = sum(d["n"] for d in nuevos_datos.values())
    nueva_tabla = "\n".join(
        f'    "{setup}": {{"n": {d["n"]}, "win": {d["win"]}, "r": {d["r"]}, "rr": {d["rr"]}, "be": {d["be"]}}},'
        for setup, d in nuevos_datos.items()
    )

    comentario = (
        f'# Medición: scripts/mide_analista.py {params["meses"]} {params["paso"]} '
        f'({fecha_medicion}, {total} trades, HTF convención A, snapshot congelado, '
        f'spread variable por hora).'
    )

    strategies_path = Path(strategies_path)
    content = strategies_path.read_text(encoding="utf-8")

    # Bloque completo: desde la declaración hasta la línea que contiene solo "}"
    patron = r"^HISTORIAL: dict\[str, dict\] = \{.*?^\}"
    reemplazo = f"HISTORIAL: dict[str, dict] = {{\n{nueva_tabla}\n}}"
    nuevo_content, n_subs = re.subn(
        patron, lambda _m: reemplazo, content, count=1, flags=re.DOTALL | re.MULTILINE
    )
    assert n_subs == 1, f"Se esperaba 1 bloque HISTORIAL, se reemplazaron {n_subs}"

    patron_comentario = r"# Medición: scripts/mide_analista\.py.*?\n"
    nuevo_content, n_com = re.subn(
        patron_comentario, lambda _m: comentario + "\n", nuevo_content, count=1
    )
    assert n_com == 1, f"No se encontró el comentario de medición ({n_com})"

    patron_docstring = r"Los números salen de scripts/mide_analista\.py \(12 meses, \d+ trades,"
    nuevo_docstring = f"Los números salen de scripts/mide_analista.py (12 meses, {total} trades,"
    nuevo_content, n_doc = re.subn(patron_docstring, lambda _m: nuevo_docstring, nuevo_content, count=1)
    assert n_doc == 1, f"No se encontró el docstring de medición ({n_doc})"

    # Verificación de sintaxis y de que el bloque quedó reemplazado una sola vez
    compile(nuevo_content, str(strategies_path), "exec")
    assert nuevo_content.count("HISTORIAL: dict[str, dict] = {") == 1
    total_escrito = sum(d["n"] for d in nuevos_datos.values())
    assert total_escrito == total

    strategies_path.write_text(nuevo_content, encoding="utf-8")

    metadata = {
        "total_trades": total,
        "fecha": fecha_medicion,
        "params": params,
        "timestamp": datetime.now().isoformat(),
    }
    if extra_meta:
        metadata.update(extra_meta)
    metadata_path = Path(metadata_path)
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] HISTORIAL actualizado: {total} trades, fecha {fecha_medicion}")
    print(f"[OK] Metadata guardada en {metadata_path}")
    return metadata


if __name__ == "__main__":
    # Medición vigente: 12m/8p, snapshot congelado, HTF convención A, R:R real (ver KNOWN_ISSUES.md)
    nuevos_datos = {
        "Retroceso a FVG + desplazamiento": {"n": 5, "win": 60.0, "r": 0.814, "rr": 1.86, "be": 35.0},
        "Retroceso a order block + desplazamiento": {"n": 1, "win": 100.0, "r": 2.94, "rr": 2.94, "be": 25.4},
        "Retroceso a FVG": {"n": 92, "win": 70.7, "r": 1.148, "rr": 2.08, "be": 32.5},
        "Retroceso a FVG (barrido en contra)": {"n": 374, "win": 65.0, "r": 0.916, "rr": 2.03, "be": 33.0},
        "Barrido + reversión": {"n": 231, "win": 70.6, "r": 1.050, "rr": 1.93, "be": 34.1},
        "Retroceso a order block (barrido en contra)": {"n": 60, "win": 68.3, "r": 0.885, "rr": 1.79, "be": 35.8},
        "Retroceso a order block": {"n": 22, "win": 68.2, "r": 0.905, "rr": 1.82, "be": 35.5},
    }
    fecha_medicion = "2025-12-23 a 2026-12-18"
    params = {"meses": 12, "paso": 8}
    extra = {"htf": "convención A (15m/1h/4h, swing=3, max_bars=600)"}
    snapshot_meta = ROOT / "data" / "m5_recent_snapshot.json"
    if snapshot_meta.exists():
        sm = json.loads(snapshot_meta.read_text(encoding="utf-8"))
        extra["dataset"] = {
            "snapshot_sha256": sm.get("sha256"),
            "pkl_sha256": sm.get("pkl_sha256"),
            "rows_snapshot": sm.get("rows"),
            "snapshot_start": sm.get("start"),
            "snapshot_end": sm.get("end"),
        }
    update_historial(nuevos_datos, fecha_medicion, params, extra_meta=extra)
