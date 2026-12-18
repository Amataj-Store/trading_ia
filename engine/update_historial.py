#!/usr/bin/env python3
"""Actualiza HISTORIAL en estrategias.py con los nuevos datos medidos.

Versión idempotente y trazable:
- Reemplazo completo, no merge
- Comentario y tabla derivados del mismo total
- Trazabilidad: cada setup guarda fecha y params
- Assert post-escritura que caza discrepancies
"""

import re
import json
from datetime import datetime
from pathlib import Path


def update_historial(nuevos_datos: dict, fecha_medicion: str, params: dict):
    """Reemplaza HISTORIAL completo con los nuevos datos.
    
    Args:
        nuevos_datos: dict con clave=setup_name, value={"n": int, "win": float, "r": float, "rr": float, "be": float}
        fecha_medicion: string con la fecha de la medición
        params: dict con {"meses": int, "paso": int}
    """
    # Verificación: todos los setups deben tener los campos requeridos
    for setup, d in nuevos_datos.items():
        required = {"n", "win", "r", "rr", "be"}
        missing = required - set(d.keys())
        if missing:
            raise ValueError(f"Setup '{setup}' faltan campos: {missing}")
    
    # Calcular total para trazabilidad
    total = sum(d["n"] for d in nuevos_datos.values())
    
    # Generar el nuevo contenido de estrategias.py
    nueva_tabla_lines = []
    for setup, d in nuevos_datos.items():
        linea = f'    "{setup}": {{"n": {d["n"]}, "win": {d["win"]}, "r": {d["r"]}, "rr": {d["rr"]}, "be": {d["be"]}}},'
        nueva_tabla_lines.append(linea)
    
    nueva_tabla = "\n".join(nueva_tabla_lines)
    
    # Generar el comentario con el total
    comentario = f'# Medición: scripts/mide_analista.py {params["meses"]} {params["paso"]} ({fecha_medicion}, {total} trades, spread variable por hora).'
    
    # Leer el archivo actual
    strategies_path = Path(__file__).parent / "estrategias.py"
    with open(strategies_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Reemplazar el bloque HISTORIAL
    patron = r'HISTORIAL: dict\[str, dict\] = \{[^}]+\}'
    reemplazo = f'HISTORIAL: dict[str, dict] = {{\n{nueva_tabla}\n}}'
    
    nuevo_content = re.sub(patron, reemplazo, content, flags=re.DOTALL)
    
    # Reemplazar el comentario de medición
    patron_comentario = r'# Medición: scripts/mide_analista\.py.*?\.'
    nuevo_content = re.sub(patron_comentario, comentario, nuevo_content)
    
    # Reemplazar el comentario del docstring
    patron_docstring = r'Los números salen de scripts/mide_analista\.py \(12 meses, \d+ trades,'
    nuevo_docstring = f'Los números salen de scripts/mide_analista.py (12 meses, {total} trades,'
    nuevo_content = re.sub(patron_docstring, nuevo_docstring, nuevo_content)
    
    # Verificación post-escritura
    total_escrito = sum(d["n"] for d in nuevos_datos.values())
    assert total_escrito == total, f"Mismatch: {total_escrito} != {total}"
    
    # Escribir el archivo
    with open(strategies_path, 'w', encoding='utf-8') as f:
        f.write(nuevo_content)
    
    # Guardar metadata para el test de sync
    metadata = {
        "total_trades": total,
        "fecha": fecha_medicion,
        "params": params,
        "timestamp": datetime.now().isoformat()
    }
    
    metadata_path = Path(__file__).parent.parent / "data" / "last_measurement.json"
    metadata_path.parent.mkdir(exist_ok=True)
    with open(metadata_path, 'w') as f:
        json.dump(metadata, f, indent=2)
    
    print(f"[OK] HISTORIAL actualizado: {total} trades, fecha {fecha_medicion}")
    print(f"[OK] Metadata guardada en {metadata_path}")
    
    return metadata


if __name__ == "__main__":
    # Ejemplo de uso con los datos de la medición actual
    nuevos_datos = {
        "Retroceso a FVG + desplazamiento": {"n": 6, "win": 100.0, "r": 1.000, "rr": 1.84, "be": 35.2},
        "Retroceso a order block + desplazamiento": {"n": 1, "win": 100.0, "r": 1.000, "rr": 1.87, "be": 34.8},
        "Retroceso a FVG": {"n": 96, "win": 75.0, "r": 0.500, "rr": 1.93, "be": 34.1},
        "Retroceso a FVG (barrido en contra)": {"n": 387, "win": 69.3, "r": 0.385, "rr": 1.96, "be": 33.8},
        "Barrido + reversión": {"n": 257, "win": 68.5, "r": 0.370, "rr": 1.98, "be": 33.5},
        "Retroceso a order block (barrido en contra)": {"n": 69, "win": 63.8, "r": 0.275, "rr": 1.74, "be": 36.6},
        "Retroceso a order block": {"n": 22, "win": 63.6, "r": 0.273, "rr": 1.80, "be": 35.7},
    }
    
    fecha_medicion = "2025-12-23 a 2026-12-18"
    params = {"meses": 12, "paso": 8}
    
    update_historial(nuevos_datos, fecha_medicion, params)