"""Detector del patrón fractal del usuario + caja de apertura NY.

El patrón se conserva como herramienta visual: el backtest 2009-2025 dio
50,2% de acierto y -0,134 R por trade con spread. No se usa como sistema
de entrada automático.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")

WINDOWS = ((8, 12), (2, 5))


def _ny_hour(ts: pd.Timestamp) -> int:
    return ts.tz_convert(NY).hour if ts.tzinfo else ts.tz_localize("UTC").tz_convert(NY).hour


def _in_window(ts) -> str | None:
    h = _ny_hour(ts)
    for a, b in WINDOWS:
        if a <= h < b:
            return "NY" if a == 8 else "Londres"
    return None


def detect_fractal(df: pd.DataFrame, fractal_len: int = 3, max_signals: int = 80):
    if df is None or len(df) < fractal_len + 3:
        return {"signals": [], "stats": {}, "windows": WINDOWS}
    d = df.tail(4000)
    o = d["open"].to_numpy(float)
    h = d["high"].to_numpy(float)
    l = d["low"].to_numpy(float)
    c = d["close"].to_numpy(float)
    times = list(d.index)
    n = len(d)
    signals = []
    for i in range(fractal_len, n):
        win = _in_window(times[i])
        if not win:
            continue
        red_prev = c[i - 1] < o[i - 1]
        green_prev = c[i - 1] > o[i - 1]
        if red_prev and c[i] > o[i]:
            low_n = np.min(l[i - fractal_len : i])
            if abs(l[i - 1] - low_n) < 1e-9 and l[i] > l[i - 1] and c[i] > h[i - 1]:
                signals.append(
                    {
                        "time": int(times[i].timestamp()),
                        "dir": "long",
                        "entry": round(float(o[i + 1]), 5) if i + 1 < n else round(float(c[i]), 5),
                        "sl": round(float(l[i - 1]), 5),
                        "signal_close": round(float(c[i]), 5),
                        "session": win,
                        "pattern_time": int(times[i - 1].timestamp()),
                    }
                )
        elif green_prev and c[i] < o[i]:
            high_n = np.max(h[i - fractal_len : i])
            if abs(h[i - 1] - high_n) < 1e-9 and h[i] < h[i - 1] and c[i] < l[i - 1]:
                signals.append(
                    {
                        "time": int(times[i].timestamp()),
                        "dir": "short",
                        "entry": round(float(o[i + 1]), 5) if i + 1 < n else round(float(c[i]), 5),
                        "sl": round(float(h[i - 1]), 5),
                        "signal_close": round(float(c[i]), 5),
                        "session": win,
                        "pattern_time": int(times[i - 1].timestamp()),
                    }
                )

    # resultado 1:1 (solo informativo) usando las 24 velas siguientes
    for s in signals:
        idx = next((k for k in range(n) if int(times[k].timestamp()) == s["time"]), None)
        risk = abs(s["entry"] - s["sl"])
        s["risk"] = round(risk, 5)
        s["tp"] = round(s["entry"] + risk if s["dir"] == "long" else s["entry"] - risk, 5)
        s["rr"] = 1.0
        if idx is None or idx + 2 >= n or risk <= 0:
            s["result"] = "abierta"
            continue
        res = "abierta"
        for j in range(idx + 1, min(n, idx + 25)):
            if s["dir"] == "long":
                hit_sl = l[j] <= s["sl"]
                hit_tp = h[j] >= s["tp"]
            else:
                hit_sl = h[j] >= s["sl"]
                hit_tp = l[j] <= s["tp"]
            if hit_sl and hit_tp:
                res = "dudosa"
                break
            if hit_tp:
                res = "ganada"
                break
            if hit_sl:
                res = "perdida"
                break
        s["result"] = res

    closed = [s for s in signals if s["result"] in ("ganada", "perdida")]
    wins = sum(1 for s in closed if s["result"] == "ganada")
    stats = {
        "signals": len(signals),
        "closed": len(closed),
        "winrate": round(wins / len(closed) * 100, 1) if closed else None,
        "expectancy_r": round((wins - (len(closed) - wins)) / len(closed), 3) if closed else None,
        "note": "Visual. Backtest 2009-2025: 50,2% y -0,134 R con spread. No es sistema de entrada.",
    }
    return {"signals": signals[-max_signals:], "stats": stats, "windows": WINDOWS}


def _box_bounds(day):
    start = datetime.combine(day, time(9, 15), tzinfo=NY)
    end = datetime.combine(day, time(9, 30), tzinfo=NY)
    return start, end


def ny_box(df: pd.DataFrame, now: datetime | None = None, days: int = 12, fixed_sl: float | None = 10.0):
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    now_ny = now.astimezone(NY)
    today = now_ny.date()
    rows = []

    for back in range(days + 2, -1, -1):
        day = today - timedelta(days=back)
        bs, be = _box_bounds(day)
        bs_u, be_u = bs.astimezone(UTC), be.astimezone(UTC)
        box = df[(df.index >= bs_u) & (df.index < be_u)]
        if box.empty:
            continue
        row = {
            "date": day.isoformat(),
            "start": int(bs_u.timestamp()),
            "end": int(be_u.timestamp()),
            "open": round(float(box["open"].iloc[0]), 5),
            "high": round(float(box["high"].max()), 5),
            "low": round(float(box["low"].min()), 5),
            "close": round(float(box["close"].iloc[-1]), 5),
            "range": round(float(box["high"].max() - box["low"].min()), 5),
            "breakout": None,
            "status": "sin romper",
        }
        if now_ny > be:
            scan_end = datetime.combine(day, time(12, 0), tzinfo=NY).astimezone(UTC)
            after = df[(df.index >= be_u) & (df.index <= min(scan_end, now))]
            br = None
            for ts, bar in after.iterrows():
                if bar["close"] > row["high"]:
                    br = ("long", ts, float(bar["close"]), float(bar["low"]), float(bar["high"]))
                    break
                if bar["close"] < row["low"]:
                    br = ("short", ts, float(bar["close"]), float(bar["high"]), float(bar["low"]))
                    break
            if br:
                direction, ts, entry, candle_low, candle_high = br
                row["breakout"] = {
                    "dir": direction,
                    "time": int(ts.timestamp()),
                    "entry": round(entry, 5),
                    "sl_box": round(row["low"] if direction == "long" else row["high"], 5),
                    "sl_candle": round(candle_low if direction == "long" else candle_high, 5),
                    "sl_fixed": round(entry - (fixed_sl if fixed_sl is not None else row["range"]) if direction == "long"
                                      else entry + (fixed_sl if fixed_sl is not None else row["range"]), 5),
                }
                row["status"] = "ruptura alcista" if direction == "long" else "ruptura bajista"
                # resultado a 1:1 y 12:00 con cada SL
                for key in ("sl_box", "sl_candle", "sl_fixed"):
                    sl = row["breakout"][key]
                    risk = abs(entry - sl)
                    tp = entry + risk if direction == "long" else entry - risk
                    res = "abierta"
                    for _, bar in df[(df.index > ts) & (df.index <= scan_end)].iterrows():
                        if direction == "long":
                            hit_sl, hit_tp = bar["low"] <= sl, bar["high"] >= tp
                        else:
                            hit_sl, hit_tp = bar["high"] >= sl, bar["low"] <= tp
                        if hit_sl and hit_tp:
                            res = "dudosa"
                            break
                        if hit_sl:
                            res = "perdida"
                            break
                        if hit_tp:
                            res = "ganada"
                            break
                    row["breakout"][f"result_{key}"] = res
        elif bs_u <= now <= be_u:
            row["status"] = "formando caja"
        elif now < bs_u:
            continue
        rows.append(row)

    rows = rows[-days:]
    latest = rows[-1] if rows else None
    today_row = next((r for r in rows if r["date"] == today.isoformat()), None)
    return {
        "rows": rows,
        "latest": latest,
        "today": today_row,
        "fixed_sl": fixed_sl,
        "windows": "09:15–09:29 NY",
    }
