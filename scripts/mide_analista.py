# -*- coding: utf-8 -*-
"""Mide los escenarios del analista sobre el histórico del oro M5.

Reconstruye, para cada instante del pasado, lo que el analista habría dicho
(motor real: compute_smc + build_levels + build_analyst) y simula el plan
hasta su resolución:

- Entrada: al precio si el estado era "listo" (precio dentro de zona), o como
  orden pendiente en el borde de la zona (se cancela si antes toca la invalida).
- Resultado: objetivo (+R:R planeado) o invalida (-1 R). Si una misma vela
  toca ambos, se cuenta PÉRDIDA (criterio pesimista).
- Tiempo máximo: 24 h; si no resuelve, R = cierre/entrada en R.

Una posición a la vez (mientras hay trade abierto no se aceptan señales nuevas).
Sin filtro HTF (htf={}) y con FVG filtradas a "fresca" como hace el servidor.

Uso: python scripts/mide_analista.py [meses=12] [paso_velas=4]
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

from engine.analyst import build_analyst
from engine.data import MarketData
from engine.levels import build_levels
from engine.smc import compute_smc

PKL = Path(r"E:\Proyectos IA\trading\oro\backtest-fractal\xauusd_m5_histdata.pkl")

WARMUP = 700      # velas de contexto para compute_smc
MAX_WAIT = 24     # velas (2 h) para que se llene una entrada pendiente
MAX_HOLD = 288    # velas (24 h) antes de cerrar por tiempo
SPREAD = 0.14     # oro típico (14 puntos de 0.01)

CONFIG = {"contract_size": 100.0, "tick_size": 0.01, "tick_value": 1.0, "point": 0.01,
          "spread_points": 14, "volume_min": 0.01, "volume_step": 0.01, "volume_max": 100.0}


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


def sesion_fake(ts_epoch: int) -> dict | None:
    """Ventanas del motor: Londres 02-05 NY, NY 08-12 NY."""
    t = pd.Timestamp(ts_epoch, unit="s", tz="UTC").tz_convert("America/New_York")
    hm = t.hour * 60 + t.minute
    if 2 * 60 <= hm < 5 * 60:
        return {"active": {"key": "londres", "name": "Londres"}, "upcoming": [], "box": None, "days": []}
    if 8 * 60 <= hm < 12 * 60:
        return {"active": {"key": "ny", "name": "Nueva York"}, "upcoming": [], "box": None, "days": []}
    return None


def resolver(high: np.ndarray, low: np.ndarray, close: np.ndarray, j0: int,
             entry: float, invalid: float, target: float, is_long: bool,
             pendiente: bool) -> tuple[str, float, int]:
    """Simula el plan desde la vela j0. Devuelve (resultado, R, velas_hasta)."""
    n = len(high)
    # fase de espera de llenado (solo entrada pendiente)
    if pendiente:
        fin = min(n, j0 + MAX_WAIT)
        for j in range(j0, fin):
            toca_stop = low[j] <= invalid if is_long else high[j] >= invalid
            llena = high[j] >= entry if is_long else low[j] <= entry
            if toca_stop:  # pesimista: si en la misma vela pasa todo, cancela
                return ("cancelada", 0.0, j - j0)
            if llena:
                j0 = j
                break
        else:
            return ("expirada", 0.0, MAX_WAIT)
    fin = min(n, j0 + MAX_HOLD)
    for j in range(j0, fin):
        toca_stop = low[j] <= invalid if is_long else high[j] >= invalid
        toca_obj = high[j] >= target if is_long else low[j] <= target
        if toca_stop:  # pesimista
            return ("perdida", -1.0, j - j0)
        if toca_obj:
            return ("ganada", 1.0, j - j0)
    j = fin - 1
    riesgo = abs(entry - invalid) or 1e-9
    r = (close[j] - entry) / riesgo * (1 if is_long else -1)
    return ("tiempo", float(r), j - j0)


def main():
    meses = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    paso = int(sys.argv[2]) if len(sys.argv) > 2 else 4

    df = cargar()
    cutoff = df.index[-1] - pd.Timedelta(days=30 * meses)
    df = df[df.index >= cutoff]
    print(f"Ventana: {df.index[0]:%Y-%m-%d} → {df.index[-1]:%Y-%m-%d} ({len(df):,} velas M5, paso {paso})")

    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    ts = np.asarray(df.index.tz_convert(None).astype("datetime64[s]").astype("int64"))

    trades: list[dict] = []
    canceladas = 0
    busy_until = 0
    pasos = 0
    nivel_lv = -1
    lv_cache = None

    for i in range(WARMUP, len(df) - 1, paso):
        if i < busy_until:
            continue
        ses = sesion_fake(int(ts[i]))
        if ses is None:
            continue
        pasos += 1
        w = df.iloc[i - WARMUP:i + 1]
        smc = compute_smc(w, swing=5, max_bars=WARMUP)
        smc["fvgs"] = [z for z in (smc.get("fvgs") or []) if str(z.get("status", "")).lower() == "fresca"]
        # niveles cada 12 pasos (1 h): los objetivos cambian despacio
        if i // 12 != nivel_lv:
            lv_cache = build_levels(w.tail(500), ses)
            nivel_lv = i // 12
        px = float(close[i])
        quote = {"mid": px, "bid": px - SPREAD / 2, "ask": px + SPREAD / 2,
                 "spread": SPREAD, "spread_points": 14, "time": int(ts[i]),
                 "ny_time": pd.Timestamp(ts[i], unit="s", tz="UTC").strftime("%H:%M")}
        try:
            a = build_analyst(smc, ses, lv_cache, quote, CONFIG, "5m", htf={})
        except Exception:
            continue
        if a.get("state") == "fuera" or a.get("entry") is None or a.get("invalid") is None or a.get("target") is None:
            continue
        entry, invalid, target = float(a["entry"]), float(a["invalid"]), float(a["target"])
        is_long = a.get("direction") == "long"
        if abs(entry - invalid) < 1e-9:
            continue
        pendiente = abs(entry - px) > 1e-9
        res, r, hold = resolver(high, low, close, i + 1, entry, invalid, target, is_long, pendiente)
        if res in ("cancelada", "expirada"):
            canceladas += 1
            busy_until = i + MAX_WAIT if res == "cancelada" else i + paso
            continue
        st = a.get("setup") or {}
        trades.append({
            "setup": st.get("name", "?"),
            "sesion": (ses["active"]["key"]),
            "conf": int(a.get("confidence") or 0),
            "filtros": bool(a.get("tradeable")),
            "rr": float(a.get("rr") or 0),
            "r": r,
            "res": res,
            "hold": hold,
            "ts": int(ts[i]),
            "hora": pd.Timestamp(ts[i], unit="s", tz="UTC").tz_convert("America/New_York").hour,
        })
        busy_until = i + hold + 1
        if len(trades) % 250 == 0:
            print(f"  … {len(trades)} trades cerrados (paso {pasos})")

    print(f"\nEvaluados {pasos} instantes con sesión válida → {len(trades)} trades "
          f"({canceladas} entradas canceladas/expiradas)")
    if not trades:
        print("Sin trades: revisar filtros.")
        return

    t = pd.DataFrame(trades)
    t["bucket"] = pd.cut(t["conf"], [0, 54, 64, 74, 200], labels=["<55", "55-64", "65-74", "75+"])
    t_f = t[t["filtros"]]

    def tabla(g: pd.DataFrame, clave: str) -> pd.DataFrame:
        filas = []
        for k, sub in g.groupby(clave, observed=True):
            n = len(sub)
            win = (sub["res"] == "ganada").mean() * 100
            rr_medio = sub["rr"].mean()
            be = 100 / (1 + rr_medio)
            filas.append({
                clave: k, "trades": n,
                "ganadas%": round(win, 1),
                "R_medio": round(sub["r"].mean(), 3),
                "RR_medio": round(rr_medio, 2),
                "WR_breakeven%": round(be, 1),
                "ventaja": round(win - be, 1),
                "hold_h": round(sub["hold"].mean() * 5 / 60, 1),
                "veredicto": "SÍ" if sub["r"].mean() > 0.05 else "no",
            })
        return pd.DataFrame(filas).sort_values("R_medio", ascending=False)

    print("\n=== POR SETUP (todos los planes) ===")
    print(tabla(t, "setup").to_string(index=False))
    print("\n=== POR SESIÓN ===")
    print(tabla(t, "sesion").to_string(index=False))
    print("\n=== POR CONFIANZA ===")
    print(tabla(t, "bucket").to_string(index=False))
    if len(t_f):
        print(f"\n=== SOLO LOS QUE CUMPLÍAN FILTROS ({len(t_f)} trades) ===")
        print(tabla(t_f, "setup").to_string(index=False))
    t["trim"] = pd.to_datetime(t["ts"], unit="s", utc=True).dt.tz_localize(None).dt.to_period("Q").astype(str)
    print("\n=== ESTABILIDAD POR TRIMESTRE (R medio y % ganadas; n entre paréntesis) ===")
    print("Un setup fiable gana en todos los trimestres; si solo gana en uno, fue una racha.")
    est = t.groupby(["setup", "trim"]).agg(n=("r", "size"), win=("res", lambda x: (x == "ganada").mean() * 100), r=("r", "mean")).reset_index()
    for nombre, sub in est.groupby("setup"):
        if sub["n"].sum() < 20:
            continue
        celdas = "  ".join(f"{row.trim}: {row.r:+.2f}R {row.win:.0f}% ({row.n})" for row in sub.itertuples())
        neg = int((sub["r"] <= 0).sum())
        print(f"{nombre}\n   {celdas}\n   → {'ESTABLE' if neg == 0 else f'FRÁGIL: {neg} trimestre(s) sin ventaja'}")
    mitad = t["ts"].median()
    print("\n=== PRIMERA vs SEGUNDA MITAD (lo aprendido en una mitad, ¿funciona en la otra?) ===")
    for lab, sub in (("1ª mitad", t[t["ts"] <= mitad]), ("2ª mitad", t[t["ts"] > mitad])):
        print(f"{lab}: {len(sub)} trades | ganadas {(sub['res'] == 'ganada').mean() * 100:.1f}% | R medio {sub['r'].mean():+.3f}")
    print("\nGlobal: {} trades | ganadas {}% | R medio {} | sin filtro HTF, spread fijo {}, criterio pesimista".format(
        len(t), round((t["res"] == "ganada").mean() * 100, 1), round(t["r"].mean(), 3), SPREAD))


if __name__ == "__main__":
    main()
