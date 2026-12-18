"""Motor SMC propio: swings, BOS/CHoCH, order blocks, FVG y liquidez.

Multi-activo (oro, plata, forex, índices): todos los umbrales absolutos
escalan con el precio o el ATR del símbolo. No usa el backend de
YupaChart: recalcula todo sobre las velas que sirve nuestro DataStore.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _f(x, nd=5):
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return round(float(x), nd)
    except Exception:
        return None


def _atr(df: pd.DataFrame, n: int = 14):
    h = df["high"].astype(float)
    l = df["low"].astype(float)
    c = df["close"].astype(float)
    prev = c.shift(1)
    tr = pd.concat([(h - l), (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
    v = tr.rolling(n, min_periods=3).mean()
    return v.fillna(tr.expanding().mean()).to_numpy()


def _ema(v, n):
    s = pd.Series(v)
    return s.ewm(span=n, adjust=False).mean().to_numpy()


def _find_pivots(h, l, swing):
    n = len(h)
    hi = np.zeros(n, dtype=bool)
    lo = np.zeros(n, dtype=bool)
    if n < swing * 2 + 1:
        return hi, lo
    for i in range(swing, n - swing):
        if h[i] >= np.max(h[i - swing : i + swing + 1]) - 1e-9:
            hi[i] = True
        if l[i] <= np.min(l[i - swing : i + swing + 1]) + 1e-9:
            lo[i] = True
    return hi, lo


def _zone_status(direction, top, bottom, h, l, start):
    """fresca / tocada / mitigada mirando lo que pasó después."""
    status = "fresca"
    for j in range(start, len(h)):
        if direction == "bull":
            if l[j] <= bottom:
                return "mitigada"
            if l[j] <= top:
                status = "tocada"
        else:
            if h[j] >= top:
                return "mitigada"
            if h[j] >= bottom:
                status = "tocada"
    return status


def _find_sweeps(h, l, c, t, hi_piv, lo_piv, atr_now, lookback=150):
    """Barridos de liquidez: mecha que supera un swing y cierra de vuelta."""
    n = len(h)
    sweeps = []
    for i in range(max(0, n - lookback), n):
        if hi_piv[i]:
            level = float(h[i])
            for j in range(i + 1, min(n, i + 15)):
                if h[j] > level + 1e-9 and c[j] < level - 1e-9:
                    sweeps.append(
                        {
                            "time": int(t[j]),
                            "type": "high",
                            "dir": "down",
                            "level": _f(level),
                            "depth": _f((h[j] - level) / atr_now if atr_now else 0, 2),
                        }
                    )
                    break
        elif lo_piv[i]:
            level = float(l[i])
            for j in range(i + 1, min(n, i + 15)):
                if l[j] < level - 1e-9 and c[j] > level + 1e-9:
                    sweeps.append(
                        {
                            "time": int(t[j]),
                            "type": "low",
                            "dir": "up",
                            "level": _f(level),
                            "depth": _f((level - l[j]) / atr_now if atr_now else 0, 2),
                        }
                    )
                    break
    sweeps.sort(key=lambda x: x["time"])
    # deduplicar niveles casi iguales, conservando el más reciente
    clean = []
    for s in reversed(sweeps):
        if any(x["type"] == s["type"] and abs((x["level"] or 0) - (s["level"] or 0)) < 0.3 * atr_now for x in clean):
            continue
        clean.append(s)
        if len(clean) >= 4:
            break
    clean.reverse()
    return clean


def compute_smc(df: pd.DataFrame, swing: int = 5, max_bars: int = 1500):
    if df is None or len(df) < 30:
        return {
            "bias": "neutral",
            "trend": 0,
            "summary": "Sin datos suficientes para leer estructura.",
            "events": [],
            "swings": [],
            "orderBlocks": [],
            "fvgs": [],
            "fvgs_open": [],
            "liquidity": [],
            "premiumDiscount": None,
            "atr": None,
        }

    d = df.tail(max_bars).copy()
    # Velas con NaN en OHLC (pkl sucio, huecos del proveedor) rompen las
    # comparaciones silenciosamente y pueden emitir zonas con top/bottom None.
    d = d.dropna(subset=["open", "high", "low", "close"])
    if len(d) < 30:
        return {
            "bias": "neutral",
            "trend": 0,
            "summary": "Sin datos suficientes para leer estructura.",
            "events": [],
            "swings": [],
            "orderBlocks": [],
            "fvgs": [],
            "fvgs_open": [],
            "liquidity": [],
            "premiumDiscount": None,
            "atr": None,
        }
    # Timestamps en SEGUNDOS desde epoch, la unidad de todo el sistema:
    # data.py (velas, quote), sessions.py, fractal.py, analyst.py (compara
    # con quote["time"]) y el chart (lightweight-charts usa UTCTimestamp en
    # segundos). Antes se dividía entre 10**6: con un índice datetime64[ns]
    # eso da MILISEGUNDOS, el chart no encontraba las velas (xForTime → null,
    # OB/FVG/BOS/liquidez nunca se dibujaban) y la frescura de barridos y
    # desplazamientos en analyst.py daba age=0 (todo "fresco" para siempre).
    # Se normaliza según la resolución real del índice (ns/us/ms/s).
    try:
        _unit = d.index.unit  # pandas >= 2.0
    except AttributeError:  # pragma: no cover - pandas 1.x
        _unit = "ns"
    _div = {"ns": 10**9, "us": 10**6, "ms": 10**3, "s": 1}.get(_unit, 10**9)
    t = (d.index.astype("int64") // _div).to_numpy(dtype=np.int64)
    o = d["open"].to_numpy(dtype=float)
    h = d["high"].to_numpy(dtype=float)
    l = d["low"].to_numpy(dtype=float)
    c = d["close"].to_numpy(dtype=float)
    n = len(d)
    atr = _atr(d, 14)
    atr_now = float(atr[-1]) if n else 0.0
    ema50 = _ema(c, 50)
    ema200 = _ema(c, 200)

    hi_piv, lo_piv = _find_pivots(h, l, swing)

    # ---------- estructura ----------
    events = []
    ref_high = None
    ref_low = None
    trend = 0
    for i in range(n):
        j = i - swing
        if j >= 0:
            if hi_piv[j] and (ref_high is None or h[j] > ref_high):
                ref_high = h[j]
            if lo_piv[j] and (ref_low is None or l[j] < ref_low):
                ref_low = l[j]

        if ref_high is not None and c[i] > ref_high + 1e-9:
            typ = "CHoCH" if trend < 0 else "BOS"
            events.append(
                {
                    "idx": i,
                    "time": int(t[i]),
                    "type": typ,
                    "dir": "up",
                    "level": _f(ref_high),
                    "close": _f(c[i]),
                    "strength": _f(abs(c[i] - ref_high) / atr_now if atr_now else 0, 2),
                }
            )
            trend = 1
            ref_high = None
        elif ref_low is not None and c[i] < ref_low - 1e-9:
            typ = "CHoCH" if trend > 0 else "BOS"
            events.append(
                {
                    "idx": i,
                    "time": int(t[i]),
                    "type": typ,
                    "dir": "down",
                    "level": _f(ref_low),
                    "close": _f(c[i]),
                    "strength": _f(abs(c[i] - ref_low) / atr_now if atr_now else 0, 2),
                }
            )
            trend = -1
            ref_low = None

    # swings confirmados (últimos 12)
    swings = []
    for i in range(n - 1, max(swing, n - 400), -1):
        if hi_piv[i]:
            swings.append({"time": int(t[i]), "price": _f(h[i]), "type": "high"})
        elif lo_piv[i]:
            swings.append({"time": int(t[i]), "price": _f(l[i]), "type": "low"})
        if len(swings) >= 12:
            break
    swings.reverse()

    # barridos recientes de liquidez (mecha fuera, cierre dentro)
    sweeps = _find_sweeps(h, l, c, t, hi_piv, lo_piv, atr_now)

    # ---------- order blocks ----------
    blocks = []
    for ev in events[-10:]:
        i = ev["idx"]
        if i < 5:
            continue
        if ev["dir"] == "up":
            cand = [k for k in range(max(0, i - 6), i) if c[k] < o[k]]
            if not cand:
                continue
            k = min(cand, key=lambda x: l[x])
            top, bottom = float(h[k]), float(l[k])
            direction = "bull"
        else:
            cand = [k for k in range(max(0, i - 6), i) if c[k] > o[k]]
            if not cand:
                continue
            k = max(cand, key=lambda x: h[x])
            top, bottom = float(h[k]), float(l[k])
            direction = "bear"
        if top - bottom <= 0:
            continue
        if _f(top) <= _f(bottom):
            continue  # rango menor que la precisión mostrada (5 decimales)
        status = _zone_status(direction, top, bottom, h, l, i + 1)
        if status == "mitigada":
            continue
        disp = abs(c[i] - ev["level"]) / atr_now if atr_now else 0
        blocks.append(
            {
                "time": int(t[k]),
                "end_time": int(t[min(n - 1, ev["idx"] + 20)]),
                "dir": direction,
                "top": _f(top),
                "bottom": _f(bottom),
                "mid": _f((top + bottom) / 2),
                "status": status,
                "strength": _f(min(3.0, disp), 2),
                "event_time": ev["time"],
                "event_type": ev["type"],
            }
        )

    # deduplicar bloques muy solapados (nos quedamos con el más reciente)
    dedup = []
    for b in reversed(blocks):
        overlap = False
        for x in dedup:
            if x["dir"] != b["dir"]:
                continue
            inter = min(x["top"], b["top"]) - max(x["bottom"], b["bottom"])
            if inter > 0 and inter > 0.6 * (b["top"] - b["bottom"]):
                overlap = True
                break
        if not overlap:
            dedup.append(b)
        if len(dedup) >= 8:
            break
    blocks = list(reversed(dedup))

    # ---------- FVG ----------
    fvgs = []
    fvgs_open = []  # sin mitigar, con el tramo que sigue abierto (lo que dibuja el gráfico)
    # Epsilon relativo al precio: 0.01 fijo solo servía para oro y anulaba
    # los FVG en forex (1 pip = 0,0001).
    eps = max(abs(float(c[-1])) * 1e-6, 1e-12)
    for i in range(2, n):
        if l[i] > h[i - 2] + eps:
            top, bottom, direction = float(l[i]), float(h[i - 2]), "bull"
        elif h[i] < l[i - 2] - eps:
            top, bottom, direction = float(l[i - 2]), float(h[i]), "bear"
        else:
            continue
        status = _zone_status(direction, top, bottom, h, l, i + 1)
        if status == "mitigada":
            continue
        if _f(top) <= _f(bottom):
            continue  # hueco menor que la precisión mostrado
        gap = top - bottom
        if i + 1 < n and gap >= 0.1 * (atr_now or 0):
            if direction == "bull":
                rem_top, rem_bottom = min(top, float(l[i + 1:].min())), bottom
            else:
                rem_top, rem_bottom = top, max(bottom, float(h[i + 1:].max()))
            if _f(rem_top) > _f(rem_bottom):
                fvgs_open.append({"time": int(t[i - 1]), "dir": direction, "top": _f(rem_top), "bottom": _f(rem_bottom), "status": status})
        elif i + 1 >= n and gap >= 0.1 * (atr_now or 0):
            fvgs_open.append({"time": int(t[i - 1]), "dir": direction, "top": _f(top), "bottom": _f(bottom), "status": status})
        fvgs.append(
            {
                "time": int(t[i - 1]),
                "dir": direction,
                "top": _f(top),
                "bottom": _f(bottom),
                "mid": _f((top + bottom) / 2),
                "status": status,
                "strength": _f(gap / atr_now if atr_now else 0, 2),
            }
        )
    fvgs = fvgs[-20:]
    fvgs_open = fvgs_open[-60:]

    # ---------- liquidez / niveles iguales ----------
    # Tolerancia de "iguales": 15% del ATR con suelo relativo al precio.
    # El suelo fijo 0.15 era escala de oro y en forex agrupaba todo el histórico
    # en un EQH falso (110 toques en EURUSD).
    tol = max(0.15 * atr_now, abs(float(c[-1])) * 4e-5)
    used_hi = set()
    used_lo = set()
    liquidity = []
    piv_hi = [(i, float(h[i])) for i in range(n) if hi_piv[i]]
    piv_lo = [(i, float(l[i])) for i in range(n) if lo_piv[i]]
    for group, kind in ((piv_hi, "EQH"), (piv_lo, "EQL")):
        for a in range(len(group) - 1, -1, -1):
            ia, pa = group[a]
            if ia in used_hi or ia in used_lo:
                continue
            cluster = [(ia, pa)]
            for b in range(a - 1, -1, -1):
                ib, pb = group[b]
                if abs(pb - pa) <= tol:
                    cluster.append((ib, pb))
                    used_hi.add(ib) if kind == "EQH" else used_lo.add(ib)
            if len(cluster) >= 2:
                used_hi.add(ia) if kind == "EQH" else used_lo.add(ia)
                price = sum(p for _, p in cluster) / len(cluster)
                liquidity.append(
                    {
                        "type": kind,
                        "price": _f(price),
                        "time": int(t[cluster[0][0]]),
                        "touches": len(cluster),
                    }
                )
    liquidity.sort(key=lambda x: x["time"], reverse=True)
    liquidity = liquidity[:6]

    # swings limpios para dibujar (últimos 8)
    swing_levels = []
    for s in swings[-8:]:
        swing_levels.append({"type": s["type"], "price": s["price"], "time": s["time"]})

    # ---------- premium / descuento ----------
    look = min(200, n)
    rng_hi = float(np.max(h[-look:]))
    rng_lo = float(np.min(l[-look:]))
    price = float(c[-1])
    pos = (price - rng_lo) / (rng_hi - rng_lo) if rng_hi > rng_lo else 0.5
    pd_state = {
        "high": _f(rng_hi),
        "low": _f(rng_lo),
        "eq": _f((rng_hi + rng_lo) / 2),
        "pos": _f(pos, 3),
        "pos_pct": _f(pos * 100, 1),
        "zone": "premium" if pos > 0.62 else "descuento" if pos < 0.38 else "equilibrio",
        "ote_long": [_f(rng_lo + (rng_hi - rng_lo) * 0.21), _f(rng_lo + (rng_hi - rng_lo) * 0.38)],
        "ote_short": [_f(rng_lo + (rng_hi - rng_lo) * 0.62), _f(rng_lo + (rng_hi - rng_lo) * 0.79)],
    }

    # ---------- sesgo ----------
    score = 0
    if trend > 0:
        score += 2
    elif trend < 0:
        score -= 2
    if price > ema200[-1]:
        score += 1
    else:
        score -= 1
    if ema50[-1] > ema200[-1]:
        score += 1
    else:
        score -= 1
    slope = (ema50[-1] - ema50[-6]) / atr_now if n > 6 and atr_now else 0
    if slope > 0.06:
        score += 1
    elif slope < -0.06:
        score -= 1

    # secuencia de swings confirmados: HH/HL vs LH/LL
    highs = [s["price"] for s in swings if s["type"] == "high" and s["price"] is not None]
    lows = [s["price"] for s in swings if s["type"] == "low" and s["price"] is not None]
    structure = "mixta"
    if len(highs) >= 2 and len(lows) >= 2:
        hh = highs[-1] > highs[-2]
        hl = lows[-1] > lows[-2]
        if hh and hl:
            structure = "HH/HL"
        elif not hh and not hl:
            structure = "LH/LL"
        score += 1 if hh else -1
        score += 1 if hl else -1

    if score >= 4:
        bias = "alcista"
    elif score <= -4:
        bias = "bajista"
    elif score >= 2:
        bias = "sesgo alcista"
    elif score <= -2:
        bias = "sesgo bajista"
    else:
        bias = "neutral"

    last_ev = events[-1] if events else None
    last_bull = next((b for b in reversed(blocks) if b["dir"] == "bull"), None)
    last_bear = next((b for b in reversed(blocks) if b["dir"] == "bear"), None)
    parts = []
    if last_ev:
        parts.append(f"Último {last_ev['type']} {'alcista' if last_ev['dir'] == 'up' else 'bajista'} en {last_ev['level']}")
    parts.append(f"estructura {structure} · precio en {pd_state['zone']} ({pd_state['pos_pct']}%)")
    nb = len(blocks)
    nf = len(fvgs)
    if nb or nf:
        parts.append(f"{nb} OB y {nf} FVG activos")
    if sweeps:
        sw = sweeps[-1]
        parts.append(f"último barrido de {'máximos' if sw['type'] == 'high' else 'mínimos'} en {sw['level']}")
    summary = ". ".join(parts) + "."

    return {
        "bias": bias,
        "score": score,
        "trend": trend,
        "structure": structure,
        "atr": _f(atr_now),
        "price": _f(price),
        "ema50": _f(ema50[-1]),
        "ema200": _f(ema200[-1]),
        "ema50_slope": _f(slope, 3),
        "events": events[-8:],
        "swings": swing_levels,
        "orderBlocks": blocks,
        "fvgs": fvgs,
        "fvgs_open": fvgs_open,
        "sweeps": sweeps,
        "liquidity": liquidity,
        "premiumDiscount": pd_state,
        "lastBull": last_bull,
        "lastBear": last_bear,
        "summary": summary,
    }
