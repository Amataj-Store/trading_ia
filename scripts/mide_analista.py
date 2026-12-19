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
HTF activo por defecto (15m/1h/4h) con convención A: solo velas HTF cerradas
antes del cierre de la vela M5 actual (sin look-ahead). FVG filtradas a "fresca"
como hace el servidor. La medición usa un snapshot congelado de las velas M5
recientes de MT5 (data/m5_recent_snapshot.pkl.gz) para ser reproducible.

Uso:
  python scripts/mide_analista.py [meses=12] [paso_velas=8] [htf=1]
  python scripts/mide_analista.py --congelar   # congela el snapshot MT5 actual
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd

from engine.analyst import FACTORES_CONFLUENCIA, MIN_FACTORES, build_analyst
from engine.data import MarketData
from engine.levels import build_levels
from engine.smc import compute_smc

PKL = Path(r"E:\Proyectos IA\trading\oro\backtest-fractal\xauusd_m5_histdata.pkl")
SNAPSHOT_PATH = ROOT / "data" / "m5_recent_snapshot.pkl.gz"
SNAPSHOT_META_PATH = ROOT / "data" / "m5_recent_snapshot.json"

WARMUP = 700      # velas de contexto para compute_smc
MAX_WAIT = 24     # velas (2 h) para que se llene una entrada pendiente
MAX_HOLD = 288    # velas (24 h) antes de cerrar por tiempo
BAR_MINUTES = 5   # duración de una vela M5

CONFIG = {"contract_size": 100.0, "tick_size": 0.01, "tick_value": 1.0, "point": 0.01,
          "spread_points": 14, "volume_min": 0.01, "volume_step": 0.01, "volume_max": 100.0}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalizar_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    out = df[["open", "high", "low", "close"]].astype(float).copy()
    out.index = idx
    return out.sort_index()


def congelar_snapshot(dest: Path = SNAPSHOT_PATH, meta_path: Path = SNAPSHOT_META_PATH) -> dict:
    """Congela las velas M5 recientes de MT5 para que la medición sea reproducible."""
    t0 = time.time()
    m = MarketData(symbol="XAUUSD")
    if not len(m.recent):
        raise RuntimeError("MarketData.recent está vacío; no se puede congelar el snapshot")
    r = _normalizar_ohlc(m.recent)
    dest.parent.mkdir(parents=True, exist_ok=True)
    r.to_pickle(dest, compression="gzip")
    meta = {
        "source": "MarketData.recent (MT5)",
        "symbol": "XAUUSD",
        "rows": int(len(r)),
        "start": r.index[0].isoformat(),
        "end": r.index[-1].isoformat(),
        "sha256": _sha256(dest),
        "pkl_path": str(PKL),
        "pkl_sha256": _sha256(PKL) if PKL.exists() else None,
        "created": datetime.now().isoformat(),
        "load_seconds": round(time.time() - t0, 2),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def cargar(snapshot_path: Path | None = SNAPSHOT_PATH) -> pd.DataFrame:
    """Carga el histórico M5 y lo une a un snapshot congelado de MT5.

    Si existe el snapshot congelado, se valida su sha256 (y el del PKL) y se usa
    siempre el mismo. Si no existe, cae a MarketData.recent en vivo con un aviso:
    la medición deja de ser reproducible entre ejecuciones.
    """
    df = _normalizar_ohlc(pd.read_pickle(PKL))
    recent = None
    if snapshot_path is not None and Path(snapshot_path).exists():
        sp = Path(snapshot_path)
        if sp == SNAPSHOT_PATH and SNAPSHOT_META_PATH.exists():
            meta = json.loads(SNAPSHOT_META_PATH.read_text(encoding="utf-8"))
            if meta.get("sha256") and _sha256(sp) != meta["sha256"]:
                raise RuntimeError(f"Snapshot corrupto (sha256 no coincide): {sp}")
            if meta.get("pkl_sha256") and PKL.exists() and _sha256(PKL) != meta["pkl_sha256"]:
                raise RuntimeError(
                    f"El PKL histórico cambió respecto al snapshot congelado ({PKL}); "
                    "congela un nuevo snapshot con --congelar"
                )
        recent = _normalizar_ohlc(pd.read_pickle(sp))
    else:
        print(
            "AVISO: snapshot congelado no encontrado; usando MarketData.recent en vivo "
            "(la medición NO será reproducible entre ejecuciones)",
            file=sys.stderr,
        )
        try:
            m = MarketData(symbol="XAUUSD")
            if len(m.recent):
                recent = _normalizar_ohlc(m.recent)
        except Exception:
            recent = None
    if recent is not None and len(recent):
        r = recent[~recent.index.isin(df.index)]
        df = pd.concat([df, r]).sort_index()
    return df


def spread_por_hora(ts_ny):
    """Spread típico del oro (XAUUSD) en unidades de precio, según hora NY.

    Valores conservadores (más altos que el promedio) para de-inflar el backtest.
    El spread real varía por broker y condiciones de mercado; estos son puntos
    de partida razonables para un retail típico.

    Args:
        ts_ny: pandas.Timestamp ya convertido a America/New_York.

    Returns:
        float: spread en unidades de precio (0.14 == 14 puntos de 0.01).
    """
    h = ts_ny.hour + ts_ny.minute / 60.0

    # Rollover / madrugada: spread más ancho (liquidez baja)
    if h >= 22.0 or h < 0.5:
        return 0.50
    # Asia
    if h < 2.0:
        return 0.18
    # Londres pre-market
    if h < 7.0:
        return 0.16
    # NY pre-open (07:00-09:30): volatilidad creciente
    if h < 9.5:
        return 0.25
    # NY open (09:30-16:00): spread más ancho por volatilidad
    if h < 16.0:
        return 0.30
    # NY close (16:00-20:00): liquidez decreciente
    if h < 20.0:
        return 0.25
    # Pre-Asia (20:00-22:00)
    return 0.20


# ---------------------------------------------------------------- HTF
# Mismos parámetros que server.htf_snapshot (compute_smc swing=3, max_bars=600)
# y resample alineado con _resample_frame. Diferencia deliberada (convención A):
# solo se usan velas HTF cerradas antes del cierre de la vela M5 actual.
HTF_TFS = (("15m", "15min", 15), ("1h", "1h", 60), ("4h", "4h", 240))
HTF_WINDOW_BARS = 600
HTF_SWING = 3


def _resample_htf(df5: pd.DataFrame, rule: str) -> pd.DataFrame:
    out = df5.resample(rule, label="left", closed="left", origin="start_day").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    )
    return out.dropna(subset=["open", "high", "low", "close"])


def precompute_htf(df5: pd.DataFrame) -> dict:
    """Resamplea M5 -> 15m/1h/4h UNA vez. No calcula SMC todavía.

    Devuelve {tf: {"bars": df_tf, "close_time": index + duración_tf}}. El SMC se
    calcula en get_htf_at() solo sobre velas ya cerradas (convención A), por lo
    que no hay look-ahead aunque compute_smc internamente mire hasta el final
    del frame que recibe.
    """
    datos = {}
    for nombre, regla, minutos in HTF_TFS:
        bars = _resample_htf(df5, regla)
        if bars.empty:
            datos[nombre] = None
            continue
        datos[nombre] = {
            "bars": bars,
            "close_time": bars.index + pd.Timedelta(minutes=minutos),
            "cache_n": -1,
            "cache_val": None,
        }
    return datos


def _normalizar_tiempo(valor) -> pd.Timestamp:
    if isinstance(valor, (int, float, np.integer, np.floating)):
        return pd.Timestamp(int(valor), unit="s", tz="UTC")
    ts = pd.Timestamp(valor)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def get_htf_at(htf_data: dict, decision_time) -> dict:
    """Contexto HTF en decision_time usando SOLO velas cerradas (convención A)."""
    dt = _normalizar_tiempo(decision_time)
    out = {}
    for nombre, _, _ in HTF_TFS:
        item = htf_data.get(nombre)
        if not item:
            out[nombre] = {"bias": "neutral", "score": 0.0, "structure": "sin datos"}
            continue
        n_cerradas = int(item["close_time"].searchsorted(dt, side="right"))
        if n_cerradas < 30:
            out[nombre] = {"bias": "neutral", "score": 0.0, "structure": "sin datos"}
            continue
        if item.get("cache_n") != n_cerradas:
            inicio = max(0, n_cerradas - HTF_WINDOW_BARS)
            ventana = item["bars"].iloc[inicio:n_cerradas]
            smc = compute_smc(ventana, swing=HTF_SWING, max_bars=HTF_WINDOW_BARS)
            item["cache_n"] = n_cerradas
            item["cache_val"] = {
                "bias": smc.get("bias", "neutral"),
                "score": float(smc.get("score") or 0.0),
                "structure": smc.get("structure", "neutral") or "neutral",
            }
        out[nombre] = dict(item["cache_val"])
    return out


def build_htf_snapshot(df5: pd.DataFrame, decision_time) -> dict:
    """Atajo de conveniencia (tests): precompute_htf + get_htf_at para un instante."""
    return get_htf_at(precompute_htf(df5), decision_time)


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
            riesgo = abs(entry - invalid) or 1e-9
            rr_real = abs(target - entry) / riesgo
            return ("ganada", rr_real, j - j0)
    j = fin - 1
    riesgo = abs(entry - invalid) or 1e-9
    r = (close[j] - entry) / riesgo * (1 if is_long else -1)
    return ("tiempo", float(r), j - j0)


def main():
    if len(sys.argv) > 1 and sys.argv[1].strip().lower() == "--congelar":
        meta = congelar_snapshot()
        print(json.dumps({k: meta[k] for k in ("rows", "start", "end", "sha256", "pkl_sha256", "created")},
                         ensure_ascii=False, indent=2))
        return
    meses = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    paso = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    usar_htf = True
    if len(sys.argv) > 3:
        usar_htf = sys.argv[3].strip().lower() not in ("0", "sin", "off", "false", "no")

    df_all = cargar()
    cutoff = df_all.index[-1] - pd.Timedelta(days=30 * meses)
    htf_data = None
    if usar_htf:
        # 140 días extra antes de la ventana para que 4h tenga historia suficiente
        htf_src = df_all[df_all.index >= cutoff - pd.Timedelta(days=140)]
        htf_data = precompute_htf(htf_src)
        htf_label = "HTF activado (15m/1h/4h, convención A, swing=3, max_bars=600)"
    else:
        htf_label = "sin filtro HTF"
    df = df_all[df_all.index >= cutoff]
    print(f"Ventana: {df.index[0]:%Y-%m-%d} → {df.index[-1]:%Y-%m-%d} ({len(df):,} velas M5, paso {paso})")
    print(f"Modo: {htf_label}")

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
        ts_ny = pd.Timestamp(ts[i], unit="s", tz="UTC").tz_convert("America/New_York")
        spread = spread_por_hora(ts_ny)
        quote = {"mid": px, "bid": px - spread / 2, "ask": px + spread / 2,
                 "spread": spread, "spread_points": 14, "time": int(ts[i]),
                 "ny_time": ts_ny.strftime("%H:%M")}
        # HTF convención A: solo velas cerradas al cierre de esta vela M5
        decision_time = df.index[i] + pd.Timedelta(minutes=BAR_MINUTES)
        htf_i = get_htf_at(htf_data, decision_time) if usar_htf else {}
        a = build_analyst(smc, ses, lv_cache, quote, CONFIG, "5m", htf=htf_i)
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
    print("\nGlobal: {} trades | ganadas {}% | R medio {} | {} | spread variable por hora, criterio pesimista".format(
        len(t), round((t["res"] == "ganada").mean() * 100, 1), round(t["r"].mean(), 3), htf_label))
    if len(t_f):
        print("Global tradeable: {} trades | ganadas {}% | R medio {} | R total {:.2f} | confluencia >= {}/{} factores".format(
            len(t_f), round((t_f["res"] == "ganada").mean() * 100, 1),
            round(t_f["r"].mean(), 3), round(float(t_f["r"].sum()), 2),
            MIN_FACTORES, len(FACTORES_CONFLUENCIA)))


if __name__ == "__main__":
    main()
