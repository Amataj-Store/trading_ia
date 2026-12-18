# -*- coding: utf-8 -*-
"""¿Los niveles de cruce EMA 9x21 hechos en Tokio/Londres reaccionan en pre/NY?

Hipótesis del usuario: cada cruce EMA 9x21 durante Tokio o Londres deja un
nivel (soporte/resistencia) que el precio vuelve a tocar y respeta en la
sesión pre-mercado / Nueva York posterior.

Prueba:
1. Evento: cruce EMA9/EMA21 en Tokio (20:00-03:00 NY) o Londres (03:00-08:00 NY).
   Nivel = cierre de la vela del cruce.
2. Ventana de reacción: desde las 04:00 NY hasta las 16:00 NY del mismo día
   bursátil (el día rueda a las 17:00 NY; los cruces de la noche cuentan para
   el día siguiente).
3. Primer toque del nivel dentro de la ventana -> se simula un trade desde el
   toque (stop 0.5 ATR del cruce, objetivo 2R, máx 4 h).
   - continuación: compra si el cruce fue al alza, venta si fue a la baja.
   - reversión: al revés.
4. CONTROL: mismo procedimiento con un nivel "sin significado" = cierre de un
   instante cualquiera de Tokio/Londres (mismo horario, misma mecánica).
   Si el cruce no le gana al control, el nivel no aporta.

Uso: python scripts/analiza_cruce_sesion.py [anios=5]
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
from scripts.analiza_cruce_trade import resolver

TOL = 0.10     # margen del toque, en ATR del cruce
SL_ATR = 0.5
RR = 2.0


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
    atr = tr.rolling(14).mean().to_numpy()

    up = (ema9 > ema21) & (ema9.shift(1) <= ema21.shift(1))
    dn = (ema9 < ema21) & (ema9.shift(1) >= ema21.shift(1))
    direccion = np.where(up.to_numpy(), 1, np.where(dn.to_numpy(), -1, 0))

    ny = df.index.tz_convert("America/New_York")
    hm = (ny.hour * 60 + ny.minute).to_numpy()
    tokio = (hm >= 20 * 60) | (hm < 3 * 60)
    londres = (hm >= 3 * 60) & (hm < 8 * 60)

    # día bursátil: rueda a las 17:00 NY -> se suma 7 h y se toma la fecha
    dia = (ny + pd.Timedelta(hours=7)).date
    # inicio (04:00) y fin (16:00) de la ventana de reacción, en tiempo UTC
    dia_s = pd.Series(dia, index=df.index)
    inicio = pd.DatetimeIndex(dia_s.map(lambda d: pd.Timestamp(d, tz="America/New_York") + pd.Timedelta(hours=4))
                              ).tz_convert("UTC").asi8
    fin = pd.DatetimeIndex(dia_s.map(lambda d: pd.Timestamp(d, tz="America/New_York") + pd.Timedelta(hours=16))
                           ).tz_convert("UTC").asi8
    ts_ns = df.index.asi8

    def evaluar(indices: list[int], dirs: list[int]):
        """Devuelve (eventos, tocan, R_cont, R_rev)."""
        eventos = tocan = 0
        r_cont, r_rev = [], []
        for i, d in zip(indices, dirs):
            if not np.isfinite(atr[i]) or atr[i] <= 0:
                continue
            eventos += 1
            a = max(i + 1, int(np.searchsorted(ts_ns, inicio[i])))
            b = int(np.searchsorted(ts_ns, fin[i]))
            if a >= b:
                continue
            nivel = float(cl[i])
            tol = TOL * atr[i]
            j = -1
            for k in range(a, b):
                if lo[k] <= nivel + tol and hi[k] >= nivel - tol:
                    j = k
                    break
            if j < 0:
                continue
            tocan += 1
            r_cont.append(resolver(hi, lo, cl, j, nivel, atr[i], d > 0, SL_ATR, RR))
            r_rev.append(resolver(hi, lo, cl, j, nivel, atr[i], d < 0, SL_ATR, RR))
        return eventos, tocan, np.array(r_cont), np.array(r_rev)

    filas = []
    idx = np.arange(len(df))
    cruces = set(idx[direccion != 0].tolist())

    for nombre, mascara in (("cruce Tokio", tokio), ("cruce Londres", londres),
                            ("cruce Tokio+Londres", tokio | londres)):
        sel = [int(i) for i in np.where((direccion != 0) & mascara)[0]]
        dirs = [int(direccion[i]) for i in sel]
        ev, tc, rc, rv = evaluar(sel, dirs)
        filas.append({"caso": nombre, "eventos": ev, "tocan%": round(100 * tc / max(ev, 1), 1),
                      "n_trades": tc, "gan_cont%": round(100 * (rc > 0).mean(), 1) if tc else None,
                      "R_cont": round(float(rc.mean()), 3) if tc else None,
                      "gan_rev%": round(100 * (rv > 0).mean(), 1) if tc else None,
                      "R_rev": round(float(rv.mean()), 3) if tc else None})

    # control: instantes cualesquiera de Tokio/Londres (cada 12 velas), nivel = cierre
    for nombre, mascara in (("CONTROL Tokio+Londres", tokio | londres),):
        sel = [int(i) for i in np.where(mascara & (direccion == 0))[0][::12] if i > 60]
        # dirección aleatoria equilibrada (par/ímpar) para comparar con continuación
        dirs = [1 if k % 2 == 0 else -1 for k in range(len(sel))]
        ev, tc, rc, rv = evaluar(sel, dirs)
        r_all = np.concatenate([rc, rv]) if tc else np.array([])
        filas.append({"caso": nombre, "eventos": ev, "tocan%": round(100 * tc / max(ev, 1), 1),
                      "n_trades": tc, "gan_cont%": round(100 * (rc > 0).mean(), 1) if tc else None,
                      "R_cont": round(float(rc.mean()), 3) if tc else None,
                      "gan_rev%": round(100 * (rv > 0).mean(), 1) if tc else None,
                      "R_rev": round(float(rv.mean()), 3) if tc else None})

    print(f"\nNivel del cruce -> primer toque en ventana 04:00-16:00 NY (tol {TOL} ATR)")
    print(f"Trade desde el toque: stop {SL_ATR} ATR / objetivo {RR}R / máx 4 h. Vela ambigua = pérdida.")
    print(pd.DataFrame(filas).to_string(index=False))
    print("\nBreakeven necesario: 33.3%.  'CONTROL' = nivel sin significado (cierre de un instante cualquiera).")
    print("'tocan%' = % de eventos cuyo nivel es tocado dentro de la ventana pre/NY.")


if __name__ == "__main__":
    main()
