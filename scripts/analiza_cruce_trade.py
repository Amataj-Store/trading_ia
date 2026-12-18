# -*- coding: utf-8 -*-
"""¿Se puede OPERAR el nivel del cruce EMA 9x21 en oro M5?

A diferencia de analiza_cruces.py (que mide si el precio "respeta" el nivel),
aquí se simula un trade completo:

1. Evento: cruce EMA9/EMA21 (filtro horario configurable, por defecto NY 08-13).
2. Nivel: cierre de la vela del cruce. Vale 4 h (48 velas).
3. Entrada: orden límite en el nivel cuando el precio lo toca por primera vez.
4. Stop y objetivo: a distancia fija en ATR (configurable).
5. Resolución: stop o objetivo; si no, cierre a 4 h (R parcial).
   Vela que toca stop y objetivo a la vez -> PÉRDIDA (pesimista).

Variantes:
- continuación: cruce al alza -> compra en el nivel (soporte); a la baja -> venta.
- reversión: al revés (el nivel rechaza y el precio gira contra el cruce).

Control: mismo procedimiento con un nivel "tonto" (cierre de 30 velas antes),
en instantes del mismo horario. Si el cruce no le gana al control, no aporta.

Uso: python scripts/analiza_cruce_trade.py [anios=5]
"""
from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from scripts.analiza_cruces import cargar

FUT = 48        # 4 h para que el precio toque el nivel
MAX = 48        # 4 h máximo dentro del trade
SL_ATR = 0.5    # stop a 0.5 ATR del nivel
RR = 2.0        # objetivo a 2R
TOL = 0.05      # margen del toque, en ATR


def resolver(hi, lo, cl, j, nivel, atr, is_long, sl_atr, rr) -> float:
    """Devuelve R del trade. Entrada en 'nivel' en la vela j."""
    n = len(cl)
    riesgo = sl_atr * atr
    if is_long:
        sl, tp = nivel - riesgo, nivel + rr * riesgo
    else:
        sl, tp = nivel + riesgo, nivel - rr * riesgo
    fin = min(n, j + MAX)
    for k in range(j, fin):
        toca_sl = lo[k] <= sl if is_long else hi[k] >= sl
        toca_tp = hi[k] >= tp if is_long else lo[k] <= tp
        if toca_sl:
            return -1.0
        if toca_tp:
            return rr
    c = cl[fin - 1]
    r = (c - nivel) / riesgo if is_long else (nivel - c) / riesgo
    return float(max(-1.0, min(rr, r)))


def primer_toque(hi, lo, i, nivel, tol, fut=FUT):
    fin = min(len(hi), i + 1 + fut)
    for j in range(i + 1, fin):
        if lo[j] <= nivel + tol and hi[j] >= nivel - tol:
            return j
    return -1


def main():
    anios = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    df = cargar()
    df = df[df.index >= df.index[-1] - pd.Timedelta(days=365 * anios)]
    print(f"Ventana: {df.index[0]:%Y-%m-%d} -> {df.index[-1]:%Y-%m-%d} ({len(df):,} velas M5)")

    close = df["close"]
    hi = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    cl = close.to_numpy()
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    prev = close.shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()
    atr_a = atr.to_numpy()

    up = (ema9 > ema21) & (ema9.shift(1) <= ema21.shift(1))
    dn = (ema9 < ema21) & (ema9.shift(1) >= ema21.shift(1))
    ny = df.index.tz_convert("America/New_York")
    hm = ny.hour * 60 + ny.minute
    en_ny = pd.Series((hm >= 8 * 60) & (hm < 13 * 60), index=df.index)

    filas = []
    escenarios = [("NY 08-13", en_ny), ("Todo el día", pd.Series(True, index=df.index))]

    for etiqueta, filtro in escenarios:
        eventos = []
        for serie, dirn in ((up, 1), (dn, -1)):
            for t in df.index[serie & filtro]:
                eventos.append((t, dirn))
        eventos.sort()
        acc = {k: [] for k in ("cont", "rev")}
        for t, dirn in eventos:
            i = df.index.get_loc(t)
            if not np.isfinite(atr_a[i]) or atr_a[i] <= 0:
                continue
            nivel = float(cl[i])
            j = primer_toque(hi, lo, i, nivel, TOL * atr_a[i])
            if j < 0:
                continue
            # continuación: compra si el cruce fue al alza
            acc["cont"].append(resolver(hi, lo, cl, j, nivel, atr_a[i], dirn > 0, SL_ATR, RR))
            acc["rev"].append(resolver(hi, lo, cl, j, nivel, atr_a[i], dirn < 0, SL_ATR, RR))

        # control: nivel sin significado, mismos horarios
        ctrl_pos = [i for i in range(60, len(df) - 1, 12) if filtro.iloc[i]]
        ctrl = []
        for i in ctrl_pos:
            if not np.isfinite(atr_a[i]) or atr_a[i] <= 0:
                continue
            nivel = float(cl[i - 30])
            j = primer_toque(hi, lo, i, nivel, TOL * atr_a[i])
            if j < 0:
                continue
            # dos direcciones, como si fuera una moneda
            ctrl.append(resolver(hi, lo, cl, j, nivel, atr_a[i], True, SL_ATR, RR))
            ctrl.append(resolver(hi, lo, cl, j, nivel, atr_a[i], False, SL_ATR, RR))

        for nombre, rs in (("cruce: continuación", acc["cont"]),
                           ("cruce: reversión", acc["rev"]),
                           ("CONTROL (nivel tonto)", ctrl)):
            if not rs:
                continue
            a = np.array(rs)
            win = float((a > 0).mean() * 100)
            be = 100 / (1 + RR)
            filas.append({
                "caso": nombre, "horario": etiqueta, "trades": len(a),
                "ganadas%": round(win, 1),
                "R_medio": round(float(a.mean()), 3),
                "R_total": round(float(a.sum()), 1),
                "breakeven%": round(be, 1),
                "ventaja": round(win - be, 1),
            })

    print(f"\nStop {SL_ATR} ATR · objetivo {RR}R · espera máx 4 h · trade máx 4 h")
    print(pd.DataFrame(filas).to_string(index=False))
    print("\n'ventaja' = ganadas% menos el winrate de equilibrio. Negativo = pierde a largo plazo.")


if __name__ == "__main__":
    main()
