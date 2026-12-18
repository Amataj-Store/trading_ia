#!/usr/bin/env python3
"""Diagnostico setup por setup de la diferencia 830 vs 839."""

from engine.estrategias import HISTORIAL
import json

# Volcar HISTORIAL a JSON
with open("historial_dump.json", "w") as f:
    json.dump(HISTORIAL, f, indent=2, default=str)

print("=== HISTORIAL (engine/estrategias.py) ===")
for k, v in HISTORIAL.items():
    if isinstance(v, dict):
        n = v.get("n", "?")
        print(f"{k}: n={n}")

total = sum(v.get("n", 0) for v in HISTORIAL.values() if isinstance(v, dict))
print(f"\nTOTAL HISTORIAL: {total}")