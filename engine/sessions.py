"""Sesiones de oro en hora de Nueva York.

Ventanas que usa el usuario:
  - Londres: 02:00-05:00 NY
  - NY:      08:00-12:00 NY
  - Caja NY: 09:15-09:29 NY (apertura del oro)
  - Asia:    20:00-02:00 NY (contexto nocturno)
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

NY = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")

SESSION_DEFS = [
    ("asia", "Asia", time(20, 0), time(2, 0)),
    ("londres", "Londres", time(2, 0), time(5, 0)),
    ("ny", "Nueva York", time(8, 0), time(12, 0)),
]
BOX_START = time(9, 15)
BOX_END = time(9, 30)  # última vela 09:25-09:29

# Sesiones que se pintan en el gráfico (las mismas 4 franjas que el indicador de
# TradingView, hora NY): Tokio 20:00-02:00, Londres 02:00-05:00, NY pre 07:00-09:30
# y NY apertura 09:30-12:00. No cambian las ventanas que mide el analista.
CHART_SESSION_DEFS = [
    ("asia", "Tokio", time(20, 0), time(2, 0)),
    ("londres", "Londres", time(2, 0), time(5, 0)),
    ("ny_pre", "NY pre", time(7, 0), time(9, 30)),
    ("ny_am", "NY apertura", time(9, 30), time(12, 0)),
]


def _local(day, t: time) -> datetime:
    return datetime.combine(day, t, tzinfo=NY)


def _range_for(df: pd.DataFrame, start: datetime, end: datetime):
    a = start.astimezone(UTC)
    b = end.astimezone(UTC)
    sub = df[(df.index >= a) & (df.index < b)]
    if sub.empty:
        return None
    return {
        "start": int(a.timestamp()),
        "end": int(b.timestamp()),
        "open": round(float(sub["open"].iloc[0]), 5),
        "high": round(float(sub["high"].max()), 5),
        "low": round(float(sub["low"].min()), 5),
        "close": round(float(sub["close"].iloc[-1]), 5),
        "range": round(float(sub["high"].max() - sub["low"].min()), 5),
        "bars": int(len(sub)),
    }


def _session_bounds(day, key: str):
    for k, _name, ini, fin in SESSION_DEFS:
        if k != key:
            continue
        start = _local(day, ini)
        if ini > fin:  # Asia cruza medianoche
            start = _local(day - timedelta(days=1), ini)
        end = _local(day, fin)
        return start, end
    return None, None


def _box_bounds(day):
    return _local(day, BOX_START), _local(day, BOX_END)


def _chart_bounds(day, key: str):
    """Inicio/fin de una franja visual. Asia empieza 20:00 y termina 02:00 del dia siguiente."""
    for k, _name, ini, fin in CHART_SESSION_DEFS:
        if k != key:
            continue
        start = _local(day, ini)
        if ini >= fin:
            end = _local(day + timedelta(days=1), fin)
        else:
            end = _local(day, fin)
        return start, end
    return None, None


def _chart_phase(now_ny: datetime):
    """Franja visual activa ahora mismo (tokio/londres/ny_pre/ny_am), solo para la UI."""
    today = now_ny.date()
    for back in (0, -1):  # Asia cruza medianoche: la de ayer sigue activa hoy 00:00-02:00
        day = today + timedelta(days=back)
        for key, name, _ini, _fin in CHART_SESSION_DEFS:
            start, end = _chart_bounds(day, key)
            if start <= now_ny < end:
                return {
                    "key": key,
                    "name": name,
                    "start": int(start.astimezone(UTC).timestamp()),
                    "end": int(end.astimezone(UTC).timestamp()),
                    "remaining_min": int((end - now_ny).total_seconds() // 60),
                }
    return None


def build_sessions(df: pd.DataFrame, now: datetime | None = None, days: int = 10, past_days: int = 40):
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    now_ny = now.astimezone(NY)
    today = now_ny.date()

    # recortamos para que los filtros sean baratos
    cutoff = now - timedelta(days=max(past_days + 5, days + 5))
    work = df[df.index >= cutoff]

    rows = []
    for back in range(days - 1, -1, -1):
        day = today - timedelta(days=back)
        day_row = {"date": day.isoformat(), "weekday": day.strftime("%a"), "sessions": {}}
        for key, name, _ini, _fin in SESSION_DEFS:
            start, end = _session_bounds(day, key)
            if end > now:  # sesión futura
                continue
            r = _range_for(work, start, end)
            if not r:
                continue
            r["key"] = key
            r["name"] = name
            day_row["sessions"][key] = r
        bs, be = _box_bounds(day)
        if be <= now:
            r = _range_for(work, bs, be)
            if r:
                r["key"] = "caja"
                r["name"] = "Caja NY"
                day_row["sessions"]["caja"] = r
        if day_row["sessions"]:
            rows.append(day_row)

    # promedio de rango por sesión (últimos 20 días con datos)
    avg = {}
    for key, name, _a, _b in SESSION_DEFS + [("caja", "Caja NY", BOX_START, BOX_END)]:
        vals = [d["sessions"][key]["range"] for d in rows[-20:] if key in d["sessions"]]
        avg[key] = {
            "name": name,
            "range": round(sum(vals) / len(vals), 5) if vals else None,
            "n": len(vals),
        }

    # sesión activa
    active = None
    for key, name, _a, _b in SESSION_DEFS:
        start, end = _session_bounds(today, key)
        if start <= now < end:
            s = _range_for(work, start, end)
            active = {
                "key": key,
                "name": name,
                "start": int(start.timestamp()),
                "end": int(end.timestamp()),
                "elapsed_min": int((now - start).total_seconds() // 60),
                "remaining_min": int((end - now).total_seconds() // 60),
                "range": s["range"] if s else None,
                "high": s["high"] if s else None,
                "low": s["low"] if s else None,
                "open": s["open"] if s else None,
            }
            break

    # caja NY de hoy o la última disponible
    box_today = None
    bs, be = _box_bounds(today)
    if be <= now:
        box_today = _range_for(work, bs, be)
    if not box_today:
        for d in reversed(rows):
            if "caja" in d["sessions"]:
                box_today = dict(d["sessions"]["caja"])
                box_today["date"] = d["date"]
                break

    # próximos eventos de sesión
    candidates = []
    for delta in range(0, 4):
        day = today + timedelta(days=delta)
        for key, name, ini, _fin in SESSION_DEFS:
            start = _local(day, ini)
            label = f"Abre {name}"
            candidates.append((start, label))
        candidates.append((_local(day, time(5, 0)), "Cierra Londres"))
        candidates.append((_local(day, time(12, 0)), "Cierra Nueva York"))
        candidates.append((_local(day, time(9, 15)), "Caja NY"))
        candidates.append((_local(day, time(9, 29)), "Fin caja NY"))
    future = sorted([(s, lab) for s, lab in candidates if s > now], key=lambda x: x[0])
    upcoming = []
    for s, lab in future[:4]:
        upcoming.append(
            {
                "label": lab,
                "start": int(s.timestamp()),
                "minutes": int((s - now).total_seconds() // 60),
                "time_ny": s.strftime("%H:%M"),
            }
        )

    # Franjas visuales del gráfico (hora NY), alineadas con TradingView:
    # Tokio 20:00-02:00, Londres 02:00-05:00, NY pre 07:00-09:30, NY apertura 09:30-12:00.
    # Incluye la franja en curso (active=True) para que se pinte mientras transcurre.
    bands = []
    band_days = 30
    for back in range(band_days, -1, -1):
        day = today - timedelta(days=back)
        for key, name, _i, _f in CHART_SESSION_DEFS:
            s, e = _chart_bounds(day, key)
            if s <= now_ny:
                bands.append({
                    "key": key,
                    "name": name,
                    "start": int(s.astimezone(UTC).timestamp()),
                    "end": int(e.astimezone(UTC).timestamp()),
                    "active": bool(s <= now_ny < e),
                })
    phase = _chart_phase(now_ny)

    return {
        "now_ny": now_ny.strftime("%Y-%m-%d %H:%M"),
        "ny_time": now_ny.strftime("%H:%M:%S"),
        "date_ny": now_ny.date().isoformat(),
        "active": active,
        "status": active["name"] if active else "Fuera de ventana",
        "in_window": bool(active and active["key"] in ("londres", "ny")),
        "box": box_today,
        "upcoming": upcoming,
        "days": rows[-days:],
        "averages": avg,
        "bands": bands,
        "windows": {
            "londres": "02:00–05:00",
            "ny": "08:00–12:00",
            "caja": "09:15–09:29",
            "asia": "20:00–02:00",
        },
        "chart_windows": {
            "asia": "20:00–02:00",
            "londres": "02:00–05:00",
            "ny_pre": "07:00–09:30",
            "ny_am": "09:30–12:00",
        },
        "phase": phase,
    }
