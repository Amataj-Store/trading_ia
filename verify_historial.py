#!/usr/bin/env python3
"""Verificar que HISTORIAL suma el total correcto."""

from engine.estrategias import HISTORIAL
import json

total = sum(v.get("n", 0) for v in HISTORIAL.values() if isinstance(v, dict))
print(f"HISTORIAL total: {total}")

# Verificar metadata
with open("data/last_measurement.json", "r") as f:
    meta = json.load(f)

print(f"Metadata: {meta['total_trades']} trades, fecha {meta['fecha']}")

if total == meta["total_trades"]:
    print("[OK] HISTORIAL sincronizado con metadata")
else:
    print(f"[ERROR] HISTORIAL ({total}) != metadata ({meta['total_trades']})")