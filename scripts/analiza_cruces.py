# -*- coding: utf-8 -*-
"""¿El precio del cruce EMA 9×21 en oro M5 actúa como soporte/resistencia?

Para cada cruce (al alza o a la baja) se toma el precio del cruce como nivel
estático y se mide en las 4 horas siguientes:
- vuelve%: el precio regresa a tocar ese nivel (±0.20 ATR).
- del primer toque: respeta% (se aleja >= 0.50 ATR en 5 velas sin cerrar
  0.50 ATR al otro lado) vs rompe% (cierra >= 0.50 ATR al otro lado).
Comparado con el mismo cálculo para un nivel sin significado (cierre de
30 velas antes del toque): si el cruce no supera al control, el efecto no
es del cruce.

Uso: python scripts/analiza_cruces.py [anios=5]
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

from engine.data import MarketData

PKL = Path(r"E:\Proyectos IA\trading\oro\backtest-fractal\xauusd_m5_histdata.pkl")


def cargar() -> pd.DataFrame:
    df = pd.read_pickle(PKL)
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    df.index = idx
    df = df[["open", "high", "low", "close"]].astype(float).sort_index()
    try:
        m = MarketData(symbol="XAUUSD")
        if len(m.recent):
            r = m.recent[["open", "high", "low", "close"]].astype(float)
            r = r[~r.index.isin(df.index)]
            df = pd.concat([df, r]).sort_index()
    except Exception:
        pass
    return df


def main():
    anios = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    df = cargar()
    df = df[df.index >= df.index[-1] - pd.Timedelta(days=365 * anios)]
    print(f"Ventana: {df.index[0]:%Y-%m-%d} → {df.index[-1]:%Y-%m-%d} ({len(df):,} velas M5)")

    close, high, low = df["close"], df["high"], df["low"]
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()

    up = (ema9 > ema21) & (ema9.shift(1) <= ema21.shift(1))    # cruce al alza
    dn = (ema9 < ema21) & (ema9.shift(1) >= ema21.shift(1))    # cruce a la baja
    cross = df.index.where(up | dn)
    cross = cross.dropna()

    ny = df.index.tz_convert("America/New_York")
    hm = ny.hour * 60 + ny.minute
    en_ny = (hm >= 8 * 60) & (hm < 13 * 60)
    en_ny_s = pd.Series(en_ny, index=df.index)

    hi_a = high.to_numpy()
    lo_a = low.to_numpy()
    cl_a = close.to_numpy()
    atr_a = atr.to_numpy()
    idx_pos = {t: i for i, t in enumerate(df.index)}

    FUT = 48       # 4 h para volver al nivel
    TOL, AWAY, NB = 0.20, 0.50, 5

    def medir(pos: int, nivel: float) -> tuple[int, int, int, float]:
        """Devuelve (vuelve, respeta, rompe, barras_hasta_toque)."""
        a, b = pos + 1, min(len(df), pos + 1 + FUT)
        if a >= b or not np.isfinite(atr_a[pos]) or atr_a[pos] <= 0:
            return (0, 0, 0, -1.0)
        tol = TOL * atr_a[pos]
        zona_hi, zona_lo = nivel + tol, nivel - tol
        for j in range(a, b):
            if zona_lo <= hi_a[j] and lo_a[j] <= zona_hi:   # primer toque de la zona
                # comportamiento tras el toque (5 velas)
                f0, f1 = j + 1, min(len(df), j + 1 + NB)
                seg_hi = hi_a[f0:f1]
                seg_lo = lo_a[f0:f1]
                if len(seg_hi) == 0:
                    return (1, 0, 0, float(j - pos))
                respeta = (seg_hi.max() - nivel >= AWAY * atr_a[pos]) or (nivel - seg_lo.min() >= AWAY * atr_a[pos])
                rompe = (cl_a[f0:f1].min() <= nivel - AWAY * atr_a[pos]) or (cl_a[f0:f1].max() >= nivel + AWAY * atr_a[pos])
                return (1, int(respeta), int(rompe and not respeta), float(j - pos))
        return (0, 0, 0, -1.0)

    filas = []
    for tipo, serie in (("cruce al alza", up), ("cruce a la baja", dn)):
        for filtro, etiqueta in ((en_ny_s, "NY 08-13"), (pd.Series(True, index=df.index), "Todo el día")):
            cruces = df.index[serie & filtro]
            v = r = x = 0
            toques = 0
            tiempos = []
            for t in cruces:
                p = idx_pos.get(t)
                if p is None:
                    continue
                nivel = float(cl_a[p])
                vv, rr2, xx, tt = medir(p, nivel)
                v += vv
                r += rr2
                x += xx
                if vv:
                    toques += 1
                    tiempos.append(tt)
            if v:
                filas.append({
                    "evento": tipo, "ventana": etiqueta, "cruces": len(cruces),
                    "vuelve%": round(100 * v / len(cruces), 1) if len(cruces) else 0,
                    "primeros_toques": v,
                    "respeta%": round(100 * r / v, 1),
                    "rompe%": round(100 * x / v, 1),
                    "min_a_toque": round(np.mean(tiempos) * 5, 1) if tiempos else None,
                })

    # control: nivel "tonto" = cierre de 30 velas antes, mismo filtro horario
    for filtro, etiqueta in ((en_ny_s, "NY 08-13"), (pd.Series(True, index=df.index), "Todo el día")):
        paso = 12
        posiciones = [i for i in range(60, len(df) - FUT, paso) if filtro.iloc[i]]
        v = r = x = 0
        for p in posiciones[:4000]:
            nivel = float(cl_a[max(0, p - 30)])
            vv, rr2, xx, _ = medir(p, nivel)
            v += vv
            r += rr2
            x += xx
        if v:
            filas.append({
                "evento": "CONTROL (nivel sin sentido)", "ventana": etiqueta, "cruces": len(posiciones),
                "vuelve%": round(100 * v / len(posiciones), 1),
                "primeros_toques": v,
                "respeta%": round(100 * r / v, 1),
                "rompe%": round(100 * x / v, 1),
                "min_a_toque": None,
            })

    print()
    print(pd.DataFrame(filas).to_string(index=False))
    print("\nNota: 'vuelve' = el precio regresa a tocar el nivel del cruce en <= 4 h.")
    print("'respeta' = tras el primer toque se aleja 0.5 ATR en 25 min; 'rompe' = cierra 0.5 ATR al otro lado.")


if __name__ == "__main__":
    main()
