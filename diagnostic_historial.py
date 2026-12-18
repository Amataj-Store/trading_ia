#!/usr/bin/env python3
"""Diagnostico de la discrepancia 810 vs 830."""

from engine.estrategias import HISTORIAL
if isinstance(HISTORIAL, dict):
    for k, v in HISTORIAL.items():
        if isinstance(v, dict):
            n = v.get("n", "?")
            print(f"{k}: n={n}")
    total = sum(v.get("n", 0) for v in HISTORIAL.values() if isinstance(v, dict))
    print(f"TOTAL HISTORIAL: {total}")
else:
    print(f"HISTORIAL es {type(HISTORIAL)}, largo {len(HISTORIAL)}")