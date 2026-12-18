# -*- coding: utf-8 -*-
"""¿Las SMA 9/21 en oro M5 actúan como soporte/resistencia por sesión?

Mide sobre el histórico HistData (2009-2025) más lo que haya de MT5:
- Toque: la vela llega a la línea (low/high dentro de 0.10 ATR) y cierra del lado de origen.
- Respeta: en las 5 velas siguientes se aleja >= 0.50 ATR de la línea.
- Rompe: cierra al otro lado con >= 0.25 ATR de penetración.
- Retest: en las 12 velas (1 h) siguientes vuelve a tocar la línea (>= -0.20 ATR).

Control: la misma medición con una "línea tonta" (cierre de hace 30 velas).
Si la SMA no supera al control, el efecto no es de la SMA sino de cualquier
nivel cercano.

Uso: python scripts/analiza_sma.py [anios]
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

PKL = Path(r"E:\Proyectos IA\trading\oro\backtest-fractal\xauusd_m5_histdata.pkl")

TOLE = 0.10      # banda de toque, en ATR
AWAY = 0.50      # "se aleja" = rebote válido
BREAK = 0.25     # penetración mínima para llamarlo ruptura
RETEST = 0.20    # tolerancia del retest
N_AWAY = 5       # velas para medir el rebote
N_RETEST = 12    # 1 hora para el retest

SESIONES = {
    "Asia (20-02 NY)": [(20 * 60, 24 * 60), (0, 2 * 60)],
    "Londres (03-07 NY)": [(3 * 60, 7 * 60)],
    "NY 08-13 (tu horario)": [(8 * 60, 13 * 60)],
    "Todo el día": None,
}


def cargar() -> pd.DataFrame:
    df = pd.read_pickle(PKL)
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    df.index = idx
    df = df[["open", "high", "low", "close"]].astype(float).sort_index()
    # MT5 reciente si existe en la base de la app (2025-2026)
    try:
        from engine.data import MarketData
        m = MarketData(symbol="XAUUSD")
        if len(m.recent):
            r = m.recent[["open", "high", "low", "close"]].astype(float)
            r = r[~r.index.isin(df.index)]
            df = pd.concat([df, r]).sort_index()
            print(f"HistData {df.index[0]:%Y-%m} + MT5 hasta {df.index[-1]:%Y-%m-%d}: {len(df):,} velas M5")
            return df
    except Exception:
        pass
    print(f"Solo HistData {df.index[0]:%Y-%m} a {df.index[-1]:%Y-%m}: {len(df):,} velas M5")
    return df


def fut_rolling(s: pd.Series, n: int, fn: str) -> pd.Series:
    """Máximo/mínimo de las n velas SIGUIENTES (sin contar la actual)."""
    r = s.iloc[::-1].rolling(n, min_periods=1).max() if fn == "max" else s.iloc[::-1].rolling(n, min_periods=1).min()
    return r.iloc[::-1].shift(-1)


def medir(df: pd.DataFrame, linea: pd.Series, nombre: str, anios: int | None) -> list[dict]:
    if anios:
        df = df[df.index >= df.index[-1] - pd.Timedelta(days=365 * anios)]
    close, high, low = df["close"], df["high"], df["low"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()

    line = linea.reindex(df.index)
    valid = line.notna() & atr.notna() & (atr > 0)

    tol, away, brk, rt = TOLE * atr, AWAY * atr, BREAK * atr, RETEST * atr
    f_high = fut_rolling(high, N_AWAY, "max")
    f_low = fut_rolling(low, N_AWAY, "min")
    f12_high = fut_rolling(high, N_RETEST, "max")
    f12_low = fut_rolling(low, N_RETEST, "min")

    arriba = close > line + tol
    # soporte: precio arriba, la mecha baja hasta la línea y cierra arriba
    t_sup = valid & arriba & (low <= line + tol)
    b_sup = t_sup & ((f_high - line) >= away)          # se devuelve hacia arriba
    r_sup = t_sup & ((f_low - line) <= -away)          # atraviesa hacia abajo
    # resistencia: simétrico
    t_res = valid & (close < line - tol) & (high >= line - tol)
    b_res = t_res & ((line - f_low) >= away)
    r_res = t_res & ((line - f_high) <= -away)

    # rupturas: cierre cruza la línea con fuerza; retest = vuelve a tocarla.
    # Touch de la LÍNEA MÓVIL (lo que ves en el gráfico) y desglose:
    # ¿el PRECIO vuelve al nivel original o la LÍNEA persigue al precio?
    cross_dn = valid & (prev_close > line.shift(1) + tol) & (close < line - brk)
    cross_up = valid & (prev_close < line.shift(1) - tol) & (close > line + brk)
    l0 = line  # nivel de la línea en la vela de ruptura (referencia estática)
    f12_spread_h = fut_rolling(high - line, N_RETEST, "max")
    f12_spread_l = fut_rolling(line - low, N_RETEST, "max")
    retest_dn = cross_dn & (f12_spread_h >= -rt)
    retest_up = cross_up & (f12_spread_l >= -rt)
    precio_vuelve_dn = cross_dn & (f12_high >= l0 - rt)
    precio_vuelve_up = cross_up & (f12_low <= l0 + rt)
    rt_precio_dn = retest_dn & precio_vuelve_dn
    rt_precio_up = retest_up & precio_vuelve_up
    rt_linea_dn = retest_dn & ~precio_vuelve_dn
    rt_linea_up = retest_up & ~precio_vuelve_up

    ny = df.index.tz_convert("America/New_York")
    minuto = ny.hour * 60 + ny.minute

    filas = []
    for ses, rangos in SESIONES.items():
        if rangos is None:
            m = pd.Series(True, index=df.index)
        else:
            m = pd.Series(False, index=df.index)
            for a, b in rangos:
                m |= (minuto >= a) & (minuto < b)
        for lado, tt, bb, rr in (("soporte", t_sup, b_sup, r_sup), ("resistencia", t_res, b_res, r_res)):
            n = int((tt & m).sum())
            if n:
                filas.append({
                    "linea": nombre, "sesion": ses, "lado": lado,
                    "toques": n,
                    "respeta%": round(100 * (bb & m).sum() / n, 1),
                    "rompe%": round(100 * (rr & m).sum() / n, 1),
                    "de_eso_precio%": np.nan,
                    "de_eso_linea%": np.nan,
                })
        for lado, cc, rr2, rp, rl in (
            ("rompe↓ retest", cross_dn, retest_dn, rt_precio_dn, rt_linea_dn),
            ("rompe↑ retest", cross_up, retest_up, rt_precio_up, rt_linea_up),
        ):
            n = int((cc & m).sum())
            if n:
                nr = int((rr2 & m).sum())
                filas.append({
                    "linea": nombre, "sesion": ses, "lado": lado,
                    "toques": n,
                    "respeta%": round(100 * nr / n, 1) if nr else 0.0,
                    "rompe%": np.nan,
                    "de_eso_precio%": round(100 * (rp & m).sum() / n, 1),
                    "de_eso_linea%": round(100 * (rl & m).sum() / n, 1),
                })
    return filas


def main():
    anios = int(sys.argv[1]) if len(sys.argv) > 1 else None
    df = cargar()
    close = df["close"]

    lineas = [
        ("SMA 9", close.rolling(9).mean()),
        ("SMA 21", close.rolling(21).mean()),
        ("CONTROL (cierre hace 30 velas)", close.shift(30)),
    ]
    filas: list[dict] = []
    for nombre, s in lineas:
        filas += medir(df, s, nombre, anios)

    t = pd.DataFrame(filas)
    if anios:
        print(f"\nVentana: últimos {anios} años")
    print()
    for ses in SESIONES:
        sub = t[t["sesion"] == ses]
        if sub.empty:
            continue
        print(f"=== {ses} ===")
        print(sub.drop(columns=["sesion"]).to_string(index=False))
        print()


if __name__ == "__main__":
    main()
