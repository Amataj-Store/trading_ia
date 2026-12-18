# -*- coding: utf-8 -*-
"""Pruebas del catálogo de estrategias del especialista (historial medido).

Uso: python scripts/test_estrategias.py
"""
from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.estrategias import HISTORIAL, MIN_MUESTRA, catalogo, evaluar, hist_de, prioridad  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("OK  " if cond else "FALLO ") + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


# 1) Setup con muestra grande y R positivo -> validado (seguro)
h = evaluar("Barrido + reversión")
check("Barrido + reversión validado", bool(h and h["estado"] == "validado" and h["seguro"]), str(h))
check("ventaja = win - be", h is not None and abs(h["ventaja"] - (h["win"] - h["be"])) < 1e-9, str(h and h["ventaja"]))
check("prioridad ajustada por muestra", h is not None and h["prioridad"] == prioridad(HISTORIAL["Barrido + reversión"]),
      str(h and h["prioridad"]))

# 2) Setup con poca muestra -> muestra_baja, NO seguro
h2 = evaluar("Retroceso a order block + desplazamiento")
check("order block + desplazamiento = muestra baja", bool(h2 and h2["estado"] == "muestra_baja" and not h2["seguro"]), str(h2))
h3 = evaluar("Retroceso a FVG + desplazamiento")
check("FVG + desplazamiento = muestra baja", bool(h3 and not h3["seguro"]), str(h3))

# 3) Desconocido / vacío -> None
check("setup desconocido sin historial", evaluar("Inventado") is None)
check("sin nombre sin historial", evaluar(None) is None and hist_de("") is None)

# 4) Catálogo: probados primero, ordenados por prioridad, todos con nombre
cat = catalogo()
check("catálogo no vacío", len(cat) == len(HISTORIAL), f"{len(cat)} vs {len(HISTORIAL)}")
seguros = [c["seguro"] for c in cat]
check("probados primero", seguros == sorted(seguros, reverse=True), str(seguros))
vals = [c["prioridad"] for c in cat if c["seguro"]]
check("probados por prioridad desc", vals == sorted(vals, reverse=True), str(vals))
check("todos los probados cumplen n>=MIN_MUESTRA y r>0",
      all(c["n"] >= MIN_MUESTRA and c["r"] > 0 for c in cat if c["seguro"]))
check("todos llevan nombre", all(c.get("name") for c in cat))

print()
if FAILS:
    print(f"FALLOS: {len(FAILS)} -> {', '.join(FAILS)}")
    sys.exit(1)
print("OK: estrategias del especialista")
