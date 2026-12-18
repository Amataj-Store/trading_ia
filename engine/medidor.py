# -*- coding: utf-8 -*-
"""Medición de la regla SMA como soporte/resistencia en oro M5.

Cuantifica, sobre velas M5 recientes, dos comportamientos por sesión:
- Toque/respeta: la vela llega a la SMA y el precio se aleja >= 0.5 ATR en 5 velas.
- Ruptura + retest: el cierre cruza la SMA con fuerza y el precio vuelve a
  tocar la línea en <= 1 h. Se desglosa cuántos retests son retroceso real
  del precio al nivel original y cuántos solo la línea persiguiendo al precio.
Todo se compara con una línea de control (cierre de hace 30 velas) para
saber si el efecto es de la SMA o de cualquier nivel cercano.

Umbrales (en ATR, medidos en M5): toque 0.10, rebote 0.50, ruptura 0.25,
retest 0.20. No son sagrados: están elegidos para que el rebote sea
visible sin contar ruido de mechas.
"""
from __future__ import annotations

import math  # noqa: F401 (uso futuro para umbrales dinámicos)

import pandas as pd

TOLE = 0.10
AWAY = 0.50
BREAK = 0.25
RETEST = 0.20
N_AWAY = 5
N_RETEST = 12
PERIODOS = (9, 21)

SESIONES = {
    "asia": {"nombre": "Asia (20:00-02:00 NY)", "rangos": [(20 * 60, 24 * 60), (0, 2 * 60)]},
    # Mismas ventanas que engine/sessions.py y engine/fractal.py:
    # Londres 02:00-05:00 NY y NY 08:00-12:00 NY (antes 03-07 y 08-13,
    # incongruente con las sesiones que mide y opera el analista).
    "londres": {"nombre": "Londres (02:00-05:00 NY)", "rangos": [(2 * 60, 5 * 60)]},
    "ny": {"nombre": "NY (08:00-12:00 NY)", "rangos": [(8 * 60, 12 * 60)]},
    "todo": {"nombre": "Todo el día", "rangos": None},
}


def _fut(s: pd.Series, n: int, fn: str) -> pd.Series:
    """Máximo/mínimo de las n velas SIGUIENTES (sin contar la actual)."""
    if fn == "max":
        r = s.iloc[::-1].rolling(n, min_periods=1).max()
    else:
        r = s.iloc[::-1].rolling(n, min_periods=1).min()
    return r.iloc[::-1].shift(-1)


def _pct(a, b) -> float:
    return round(100.0 * a / b, 1) if b else None


def sma_stats(df: pd.DataFrame, periodos: tuple[int, ...] = PERIODOS) -> dict:
    """Estadísticas de toque/respeta/retest por sesión para cada SMA.

    `df` debe ser M5 con columnas open/high/low/close e índice UTC.
    """
    df = df[["open", "high", "low", "close"]].astype(float).dropna()
    if len(df) < 500:
        return {"ok": False, "error": "Datos insuficientes", "velas": len(df)}

    close, high, low = df["close"], df["high"], df["low"]
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()

    tol, away, brk, rt = TOLE * atr, AWAY * atr, BREAK * atr, RETEST * atr
    f5_high, f5_low = _fut(high, N_AWAY, "max"), _fut(low, N_AWAY, "min")
    f12_high, f12_low = _fut(high, N_RETEST, "max"), _fut(low, N_RETEST, "min")

    ny = df.index.tz_convert("America/New_York")
    minuto = ny.hour * 60 + ny.minute
    masks = {}
    for key, cfg in SESIONES.items():
        if cfg["rangos"] is None:
            masks[key] = pd.Series(True, index=df.index)
        else:
            m = pd.Series(False, index=df.index)
            for a, b in cfg["rangos"]:
                m |= (minuto >= a) & (minuto < b)
            masks[key] = m

    lineas = [(f"sma{p}", close.rolling(p).mean()) for p in periodos]
    lineas.append(("control", close.shift(30)))

    sesiones_out = []
    for key, cfg in SESIONES.items():
        m = masks[key]
        item = {"key": key, "nombre": cfg["nombre"], "lineas": []}
        for nombre, line in lineas:
            line = line.reindex(df.index)
            valid = line.notna() & atr.notna() & (atr > 0)

            arriba = close > line + tol
            t_sup = valid & arriba & (low <= line + tol)
            b_sup = t_sup & ((f5_high - line) >= away)
            r_sup = t_sup & ((f5_low - line) <= -away)
            t_res = valid & (close < line - tol) & (high >= line - tol)
            b_res = t_res & ((line - f5_low) >= away)
            r_res = t_res & ((f5_high - line) >= away)

            cross_dn = valid & (prev_close > line.shift(1) + tol) & (close < line - brk)
            cross_up = valid & (prev_close < line.shift(1) - tol) & (close > line + brk)
            l0 = line
            f12_sh = _fut(high - line, N_RETEST, "max")
            f12_sl = _fut(line - low, N_RETEST, "max")
            rtest_dn = cross_dn & (f12_sh >= -rt)
            rtest_up = cross_up & (f12_sl >= -rt)
            pv_dn = cross_dn & (f12_high >= l0 - rt)
            pv_up = cross_up & (f12_low <= l0 + rt)

            n_sup = int((t_sup & m).sum())
            n_res = int((t_res & m).sum())
            n_rt = int(((cross_dn | cross_up) & m).sum())
            n_touch = int(((rtest_dn | rtest_up) & m).sum())
            n_pv = int(((pv_dn | pv_up) & m).sum())
            item["lineas"].append({
                "linea": nombre,
                "toques": n_sup + n_res,
                "respeta_pct": _pct(int((b_sup & m).sum()) + int((b_res & m).sum()), n_sup + n_res),
                "cruza_pct": _pct(int((r_sup & m).sum()) + int((r_res & m).sum()), n_sup + n_res),
                "rupturas": int(n_rt),
                "retest_pct": _pct(n_touch, n_rt),
                "retest_precio_pct": _pct(n_pv, n_rt),
                "retest_linea_pct": _pct(n_touch - n_pv, n_rt),
            })
        sesiones_out.append(item)

    return {
        "ok": True,
        "velas": int(len(df)),
        "desde": int(df.index[0].timestamp()),
        "hasta": int(df.index[-1].timestamp()),
        "dias": round((df.index[-1] - df.index[0]).total_seconds() / 86400, 1),
        "umbral": {"toque": TOLE, "rebate": AWAY, "ruptura": BREAK, "retest": RETEST},
        "sesiones": sesiones_out,
    }
