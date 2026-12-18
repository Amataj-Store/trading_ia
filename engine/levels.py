"""Niveles operativos para XAUUSD en hora de Nueva York."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

NY = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")


def _day_start(day, tz=NY):
    return datetime.combine(day, time(0, 0), tzinfo=tz)


def _prev_trading_day(df: pd.DataFrame, day, tz=NY):
    d = day - timedelta(days=1)
    for _ in range(10):
        a = _day_start(d, tz).astimezone(UTC)
        b = _day_start(d + timedelta(days=1), tz).astimezone(UTC)
        if ((df.index >= a) & (df.index < b)).any():
            return d
        d -= timedelta(days=1)
    return None


def build_levels(df: pd.DataFrame, sessions: dict, now: datetime | None = None):
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    now_ny = now.astimezone(NY)
    today = now_ny.date()
    levels = []
    if len(df):
        df = df.dropna(subset=["open", "high", "low", "close"])

    def add(label, price, kind, source, extra=None):
        if price is None:
            return
        rec = {
            "label": label,
            "price": round(float(price), 5),
            "kind": kind,
            "source": source,
            "distance": round(float(price) - float(current), 5) if current else None,
            "side": "arriba" if current and price > current else "abajo" if current else None,
        }
        if extra:
            rec.update(extra)
        levels.append(rec)

    current = None
    if len(df):
        current = float(df["close"].iloc[-1])

    # Día NY actual y anterior
    day_start = _day_start(today).astimezone(UTC)
    today_df = df[df.index >= day_start]
    if len(today_df):
        add("Máximo del día", today_df["high"].max(), "day", "day")
        add("Mínimo del día", today_df["low"].min(), "day", "day")
        add("Apertura del día", today_df["open"].iloc[0], "open", "day")

    prev = _prev_trading_day(df, today)
    if prev:
        a = _day_start(prev).astimezone(UTC)
        b = _day_start(prev + timedelta(days=1)).astimezone(UTC)
        p = df[(df.index >= a) & (df.index < b)]
        if len(p):
            add("PDH · máximo ayer", p["high"].max(), "pdh", "prev-day")
            add("PDL · mínimo ayer", p["low"].min(), "pdl", "prev-day")
            add("Cierre ayer", p["close"].iloc[-1], "close", "prev-day")

    # Semana actual (lunes 00:00 NY)
    monday = today - timedelta(days=today.weekday())
    wa = _day_start(monday).astimezone(UTC)
    week = df[df.index >= wa]
    if len(week):
        add("Apertura semanal", week["open"].iloc[0], "week-open", "week")
        add("Máximo semanal", week["high"].max(), "week", "week")
        add("Mínimo semanal", week["low"].min(), "week", "week")

    # Caja NY
    box = sessions.get("box")
    if box:
        add("Caja NY · máximo", box.get("high"), "box", "ny-box", {"box_date": box.get("date")})
        add("Caja NY · mínimo", box.get("low"), "box", "ny-box", {"box_date": box.get("date")})

    # Rango Asia/Londres de hoy (si existe)
    for key, label in (("asia", "Asia"), ("londres", "Londres"), ("ny", "NY")):
        s = None
        for d in reversed(sessions.get("days", [])):
            if d.get("date") == today.isoformat() and key in d.get("sessions", {}):
                s = d["sessions"][key]
                break
        if s:
            add(f"{label} · máximo", s["high"], "session", key)
            add(f"{label} · mínimo", s["low"], "session", key)

    # Niveles redondos cercanos, con paso proporcional al precio.
    # En oro mantiene 10 puntos; en forex/índices usa 0,005 / 0,5 / 20-100.
    if current:
        import math
        target = abs(current) * 0.002 or 1.0
        exp = math.floor(math.log10(target))
        base = 10.0 ** exp
        mult = next(m for m in (1, 2, 5, 10) if m * base >= target)
        step = mult * base
        decimals = max(0, -int(math.floor(math.log10(step))))
        base_p = round(current / step) * step
        for k in range(-2, 3):
            p = base_p + k * step
            if abs(p - current) <= 2.5 * step:
                add(f"Redondo {p:.{decimals}f}", p, "round", "round")

    # Limpiamos duplicados por etiqueta/precio y ordenamos por cercanía
    seen = set()
    out = []
    for lv in levels:
        key = (lv["label"], lv["price"])
        if key in seen:
            continue
        seen.add(key)
        lv["distance"] = round(lv["price"] - current, 5) if current else None
        lv["abs_distance"] = abs(lv["distance"]) if lv["distance"] is not None else None
        out.append(lv)
    out.sort(key=lambda x: (x["abs_distance"] is None, x["abs_distance"] or 0))
    return {"current": round(current, 5) if current else None, "levels": out}
