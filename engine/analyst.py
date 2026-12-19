"""Analista local v2: estructura + HTF + liquidez + sesiones → plan operativo.

No es un LLM: es un motor de reglas transparente. La interfaz muestra el
score de confluencia y los motivos, sin prometer aciertos ni ejecutar órdenes.
"""
from __future__ import annotations

import math

from engine.estrategias import MIN_MUESTRA
from engine.estrategias import catalogo as catalogo_setups
from engine.estrategias import evaluar as evaluar_setup

TF_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "4h": 14400,
    "12h": 43200,
    "1d": 86400,
}

# P1.2: lista cerrada de factores binarios de confluencia. `tradeable` exige al
# menos MIN_FACTORES activos. Calibrado sobre el snapshot congelado (785 trades
# todos los planes, 625 tradeable base, HTF convención A): N=4 de 8 conservaba
# 592 (94.7%), WR 69.09% vs 68.48%. P1.2.0 retira `sesion_activa` (regresión
# blanda de P0) -> 7 factores y N=3 provisional, equivalente exacto en la ventana
# medida al 4/8 anterior (la sesión siempre estaba activa en el backtest).
# Pendiente recalibrar N con R:R real en P1.2.2. Ver KNOWN_ISSUES.md puntos 7-8.
MIN_FACTORES = 3

FACTORES_CONFLUENCIA = (
    ("estructura_alineada", "Estructura alineada"),
    ("ob_fresco", "OB fresco"),
    ("fvg_abierto", "FVG abierto"),
    ("liquidez_barrida", "Liquidez barrida"),
    ("momentum_rsi", "Momentum RSI"),
    ("atr_favorable", "ATR favorable"),
    ("htf_a_favor", "HTF a favor"),
)


def _r(x, nd=5):
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return round(float(x), nd)
    except Exception:
        return None


def _fmt(x):
    if x is None:
        return "—"
    s = f"{x:,.5f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _side_of(bias: str | None) -> str | None:
    if not bias:
        return None
    b = str(bias).lower()
    if "alcista" in b:
        return "long"
    if "bajista" in b:
        return "short"
    return None


def build_analyst(
    smc: dict,
    sessions: dict,
    levels: dict,
    quote: dict,
    config: dict,
    tf: str = "5m",
    htf: dict | None = None,
    min_factores: int | None = None,
):
    htf = htf or {}
    price = quote.get("mid") or quote.get("bid") or smc.get("price")
    point = float(config.get("point") or 0.01)
    atr_floor = 0.5 if point >= 0.01 else 10 * point
    atr = max(atr_floor, float(smc.get("atr") or atr_floor))
    pd_state = smc.get("premiumDiscount") or {}
    bias_txt = smc.get("bias", "neutral")
    direction = _side_of(bias_txt)
    active = sessions.get("active")
    in_window = bool(active and active.get("key") in ("londres", "ny"))
    next_ev = (sessions.get("upcoming") or [{}])[0]
    box = sessions.get("box") or {}
    all_levels = [lv for lv in levels.get("levels", []) if lv.get("price") is not None]
    block_list = (smc.get("orderBlocks") or []) + (smc.get("fvgs") or [])
    reasons: list[str] = []
    warnings: list[str] = []
    if price is None:
        price = smc.get("price") or 0.0
    price = float(price)

    # ---------------------------------------------------------- spread
    spread = quote.get("spread")
    if spread is None:
        spread = float(config.get("spread_points") or 0) * point
    spread = float(spread or 0)
    spread_ratio = spread / atr if atr else 0
    spread_ok = spread_ratio <= 0.12
    spread_points = quote.get("spread_points")
    if spread_points is None:
        spread_points = round(spread / point) if point else 0

    # ---------------------------------------------------------- liquidez
    above: list[dict] = []
    below: list[dict] = []
    seen: set[int] = set()

    def push_level(p, label, kind):
        try:
            p = float(p)
        except Exception:
            return
        key = int(round(p / max(1e-12, atr * 0.08)))
        if key in seen:
            return
        seen.add(key)
        rec = {"price": _r(p), "label": str(label), "kind": kind}
        if p >= price + 0.12 * atr:
            above.append(rec)
        elif p <= price - 0.12 * atr:
            below.append(rec)

    for lv in all_levels:
        push_level(lv.get("price"), lv.get("label", "Nivel"), "level")
    for lq in smc.get("liquidity") or []:
        push_level(lq.get("price"), f"{lq.get('type', 'EQ')} liquidez", "liquidity")
    for sw in smc.get("swings") or []:
        push_level(sw.get("price"), "Swing alto" if sw.get("type") == "high" else "Swing bajo", "swing")
    above.sort(key=lambda x: x["price"] - price)
    below.sort(key=lambda x: price - x["price"])

    # ---------------------------------------------------------- HTF
    htf_items = []
    vote = 0
    weight = {"15m": 1, "1h": 2, "4h": 2}
    for name in ("15m", "1h", "4h"):
        item = htf.get(name)
        if not item:
            continue
        d = _side_of(item.get("bias"))
        htf_items.append(
            {
                "tf": name,
                "bias": item.get("bias"),
                "direction": d,
                "score": item.get("score"),
                "structure": item.get("structure"),
            }
        )
        if d == "long":
            vote += weight.get(name, 1)
        elif d == "short":
            vote -= weight.get(name, 1)
    htf_dir = "long" if vote >= 2 else "short" if vote <= -2 else None
    htf_strength = abs(vote)
    if not direction:
        htf_alignment = "sin sesgo local"
    elif htf_dir is None:
        htf_alignment = "mixto"
    elif htf_dir == direction:
        htf_alignment = "a favor"
    else:
        htf_alignment = "en contra"

    # ---------------------------------------------------------- barridos
    sweeps = smc.get("sweeps") or []
    last_sweep = sweeps[-1] if sweeps else None
    sweep_fresh = False
    if last_sweep and quote.get("time"):
        age = max(0, int(quote["time"]) - int(last_sweep.get("time") or 0))
        sweep_fresh = age <= 4 * 3600
    sweep_long = bool(sweep_fresh and last_sweep and last_sweep.get("dir") == "up")
    sweep_short = bool(sweep_fresh and last_sweep and last_sweep.get("dir") == "down")

    # ---------------------------------------------------------- desplazamiento
    events = smc.get("events") or []
    last_event = events[-1] if events else None
    disp_fresh = False
    disp_strength = 0.0
    if last_event and quote.get("time"):
        age = max(0, int(quote["time"]) - int(last_event.get("time") or 0))
        disp_strength = float(last_event.get("strength") or 0)
        disp_fresh = age <= 2 * 3600 and disp_strength >= 0.8

    # ---------------------------------------------------------- zona
    def zone_points(z, is_ob):
        try:
            top, bottom = float(z["top"]), float(z["bottom"])
        except Exception:
            return -99
        if top <= bottom:
            return -99
        pts = 8
        if is_ob:
            pts += 5
        status = z.get("status")
        if status == "fresca":
            pts += 5
        elif status == "tocada":
            pts += 2
        pts += min(4.0, float(z.get("strength") or 0) * 2)
        mid = (top + bottom) / 2
        pts += max(0.0, 4.0 - abs(mid - price) / atr * 2)
        eq = pd_state.get("eq")
        if eq is not None:
            if direction == "long" and bottom <= float(eq):
                pts += 4
            if direction == "short" and top >= float(eq):
                pts += 4
        return pts

    zone = None
    zone_is_ob = False
    zone_pts = -99
    if direction:
        for z in block_list:
            if z.get("dir") != ("bull" if direction == "long" else "bear"):
                continue
            if z.get("status") == "mitigada":
                continue
            top, bottom = float(z["top"]), float(z["bottom"])
            if direction == "long" and bottom > price + 0.25 * atr:
                continue
            if direction == "short" and top < price - 0.25 * atr:
                continue
            # una zona a más de 2 ATR no es un retroceso operable en 5m
            if abs((top + bottom) / 2 - price) > 2.0 * atr:
                continue
            is_ob = "event_type" in z
            pts = zone_points(z, is_ob)
            if pts > zone_pts:
                zone, zone_is_ob, zone_pts = z, is_ob, pts

    entry = invalid = target = None
    zone_type = "referencia"
    inside = False
    if direction:
        is_long = direction == "long"
        if zone:
            top, bottom = float(zone["top"]), float(zone["bottom"])
            inside = bottom <= price <= top
            entry = price if inside else (top if is_long else bottom)
            buffer = max(0.25 * atr, 0.6 if point >= 0.01 else 20 * point)
            invalid = bottom - buffer if is_long else top + buffer
            zone_type = "order_block" if zone_is_ob else "fvg"
            reasons.append(
                f"{'Order block' if zone_is_ob else 'FVG'} {'alcista' if is_long else 'bajista'} "
                f"{_fmt(bottom)}–{_fmt(top)} ({zone.get('status', 'activa')})"
            )
        else:
            ema50 = smc.get("ema50")
            ref = None
            ref_label = ""
            if ema50 and abs(price - float(ema50)) <= 2.2 * atr:
                ref = float(ema50)
                ref_label = "EMA 50"
            else:
                for s in reversed(smc.get("swings") or []):
                    p = s.get("price")
                    if p is None:
                        continue
                    if is_long and s.get("type") == "low" and float(p) < price:
                        ref = float(p) + 0.12 * atr
                        ref_label = "swing bajo"
                        break
                    if not is_long and s.get("type") == "high" and float(p) > price:
                        ref = float(p) - 0.12 * atr
                        ref_label = "swing alto"
                        break
            if ref is None or abs(price - ref) > 2.2 * atr:
                ref = price
                ref_label = "precio actual"
            entry = ref
            invalid = entry - max(1.2 * atr, 0.6 if point >= 0.01 else 20 * point) if is_long else entry + max(1.2 * atr, 0.6 if point >= 0.01 else 20 * point)
            zone_type = "referencia"
            reasons.append(f"Sin OB/FVG cercano: referencia {ref_label}")

        risk = abs(entry - invalid)
        if risk <= (0.05 if point >= 0.01 else 5 * point):
            risk = max(atr if point < 0.01 else 1.0, 20 * point)
            invalid = entry - risk if is_long else entry + risk
        # stop mínimo: 0.9 ATR para no morir por ruido
        min_risk = max(0.9 * atr, 0 if point >= 0.01 else 20 * point)
        if risk < min_risk:
            invalid = entry - min_risk if is_long else entry + min_risk
            risk = min_risk

        # ------------------------------------------------------ objetivo
        target_pool = above if is_long else below
        viable = []
        max_reach = 3.5 * atr
        for item in target_pool:
            p = float(item["price"])
            if p <= 0:
                continue
            if is_long and p <= entry + 0.45 * atr:
                continue
            if not is_long and p >= entry - 0.45 * atr:
                continue
            dist = abs(p - entry)
            if dist > max_reach:
                continue
            rr_try = dist / risk
            if 1.0 <= rr_try <= 5.0:
                viable.append((rr_try, p, item.get("label", "nivel"), item.get("kind")))
        target = None
        target_label = None
        if viable:
            good = [v for v in viable if v[0] >= 1.15]
            pick = min(good, key=lambda v: abs(v[1] - entry)) if good else max(viable, key=lambda v: v[0])
            target, target_label = pick[1], pick[2]
        else:
            target = entry + max(1.9 * risk, 1.6 * atr) * (1 if is_long else -1)
            target_label = "objetivo 1.9 R"

        reward = abs(target - entry)
        rr = reward / risk if risk else None
        risks_atr = risk / atr
    else:
        risk = None
        rr = None
        risks_atr = None

    # Sin zona OB/FVG no se propone plan: la medición de 12 meses (1.411 trades,
    # scripts/mide_analista.py) muestra R medio ≈ 0 o negativo para el fallback
    # "Referencia EMA/swing". Se espera a que se forme una zona.
    if zone is None:
        entry = invalid = target = None
        rr = None
        risk = None
        risks_atr = None

    # ---------------------------------------------------------- confluencia
    conf_items: list[dict] = []

    def add_item(label, points, max_points):
        conf_items.append({"label": label, "points": int(round(points)), "max": int(max_points)})

    if direction:
        add_item("Estructura local", 12 if bias_txt in ("alcista", "bajista") else 7, 12)
        if htf_alignment == "a favor":
            add_item("Temporalidades mayores", 13 if htf_strength >= 3 else 9, 13)
        elif htf_alignment == "en contra":
            add_item("Temporalidades mayores", 0, 13)
            warnings.append("Temporalidades mayores en contra")
        else:
            add_item("Temporalidades mayores", 4, 13)

        if zone:
            zmax = 14
            if zone.get("status") == "fresca":
                zpts = 14 if zone_is_ob else 10
            elif zone.get("status") == "tocada":
                zpts = 9 if zone_is_ob else 6
            else:
                zpts = 6
            add_item("Zona OB/FVG", zpts, zmax)
        else:
            add_item("Zona OB/FVG", 3, 14)

        pos = pd_state.get("pos")
        if pos is None:
            add_item("Premium/descuento", 3, 8)
        elif (direction == "long" and pos <= 0.5) or (direction == "short" and pos >= 0.5):
            add_item("Premium/descuento", 7, 8)
        else:
            add_item("Premium/descuento", 1, 8)
            warnings.append("Entrada en zona menos favorable del rango")

        if (direction == "long" and sweep_long) or (direction == "short" and sweep_short):
            add_item("Barrido de liquidez", 8, 8)
        elif (direction == "long" and sweep_short) or (direction == "short" and sweep_long):
            add_item("Barrido de liquidez", 0, 8)
            warnings.append("Barrido reciente en contra")
        else:
            add_item("Barrido de liquidez", 2, 8)

        if rr is not None:
            if rr >= 1.6:
                add_item("R:R", 10, 10)
            elif rr >= 1.2:
                add_item("R:R", 7, 10)
            elif rr >= 1.0:
                add_item("R:R", 4, 10)
            else:
                add_item("R:R", 0, 10)
                warnings.append("R:R por debajo de 1:1")
        else:
            add_item("R:R", 0, 10)

        if spread_ok:
            add_item("Spread", 5 if spread_ratio <= 0.06 else 3, 5)
        else:
            add_item("Spread", 0, 5)
            warnings.append(f"Spread alto: {_fmt(spread)} ({round(spread_ratio * 100)}% del ATR)")

        if disp_fresh:
            same = (direction == "long" and last_event and last_event.get("dir") == "up") or (
                direction == "short" and last_event and last_event.get("dir") == "down"
            )
            add_item("Desplazamiento", 6 if same else 0, 6)
            if not same:
                warnings.append("Último desplazamiento en contra")
        else:
            add_item("Desplazamiento", 2, 6)

        if risks_atr is not None and risks_atr > 2.2:
            warnings.append("Stop muy amplio para el ATR")
    else:
        add_item("Estructura local", 6, 12)
        add_item("Temporalidades mayores", 8 if htf_dir else 4, 13)
        add_item("Premium/descuento", 4, 8)
        add_item("Barrido de liquidez", 6 if sweep_fresh else 2, 8)
        add_item("R:R", 4, 10)
        add_item("Spread", 5 if spread_ok else 0, 5)
        add_item("Desplazamiento", 3, 6)
        if not spread_ok:
            warnings.append(f"Spread alto: {_fmt(spread)}")

    raw_points = sum(i["points"] for i in conf_items)
    max_points = sum(i["max"] for i in conf_items) or 1
    conf = 24 + 70 * raw_points / max_points
    if htf_alignment == "en contra":
        conf -= 10
    if not spread_ok:
        conf -= 5
    if direction and entry is not None and risk is not None:
        dist_entry = abs(price - entry)
        if dist_entry > 2.2 * atr:
            conf -= 6
            warnings.append("Precio extendido: no perseguir")
    conf = int(_clamp(round(conf), 12, 95))
    grade = "A" if conf >= 78 else "B" if conf >= 60 else "C"

    # ---------------------------------------------------------- sesgo neutral
    htf_txt = " · ".join(f"{i['tf']} {i['bias']}" for i in htf_items) or "sin datos"
    if direction is None:
        box_hi = box.get("high")
        box_lo = box.get("low")
        gap = 0.45 * atr
        swing_hi = next(
            (x for x in sorted((s for s in (smc.get("swings") or []) if s.get("type") == "high"), key=lambda s: float(s["price"]))
             if x.get("price") is not None and float(x["price"]) > price + gap),
            None,
        )
        swing_lo = next(
            (x for x in sorted((s for s in (smc.get("swings") or []) if s.get("type") == "low"), key=lambda s: -float(s["price"]))
             if x.get("price") is not None and float(x["price"]) < price - gap),
            None,
        )
        trigger_up = float(swing_hi["price"]) if swing_hi else (quote.get("day_high") or pd_state.get("high"))
        trigger_dn = float(swing_lo["price"]) if swing_lo else (quote.get("day_low") or pd_state.get("low"))
        inside_box = bool(box_hi and box_lo and float(box_lo) <= price <= float(box_hi))
        # La caja solo sirve de gatillo cuando el precio está FUERA de ella.
        if not inside_box and box_hi and float(box_hi) > price + gap and (trigger_up is None or float(box_hi) < trigger_up):
            trigger_up = float(box_hi)
        if not inside_box and box_lo and float(box_lo) < price - gap and (trigger_dn is None or float(box_lo) > trigger_dn):
            trigger_dn = float(box_lo)
        if trigger_up is not None and float(trigger_up) <= price + gap:
            trigger_up = quote.get("day_high") or pd_state.get("high")
        if trigger_dn is not None and float(trigger_dn) >= price - gap:
            trigger_dn = quote.get("day_low") or pd_state.get("low")

        def side_plan(tag, trigger):
            if trigger is None:
                return None
            trigger = float(trigger)
            stop = trigger - 0.8 * atr if tag == "long" else trigger + 0.8 * atr
            pool = above if tag == "long" else below
            pick = None
            for item in pool:
                p = float(item["price"])
                if tag == "long" and p <= trigger + 0.35 * atr:
                    continue
                if tag == "short" and p >= trigger - 0.35 * atr:
                    continue
                rr_try = abs(p - trigger) / abs(trigger - stop)
                if rr_try >= 1.15 and (pick is None or abs(p - trigger) < abs(float(pick["price"]) - trigger)):
                    pick = item
            if pick:
                tgt, lab = float(pick["price"]), pick.get("label", "nivel")
            else:
                tgt = trigger + 1.8 * atr if tag == "long" else trigger - 1.8 * atr
                lab = "1.8 ATR"
            r = abs(trigger - stop)
            return {
                "trigger": _r(trigger),
                "stop": _r(stop),
                "target": _r(tgt),
                "target_label": lab,
                "rr": _r(abs(tgt - trigger) / r if r else None),
            }

        long_plan = side_plan("long", trigger_up)
        short_plan = side_plan("short", trigger_dn)
        favored = "long" if htf_dir == "long" else "short" if htf_dir == "short" else None
        headline = (
            f"Sin sesgo. Ruptura ↑ {_fmt(trigger_up)} / ↓ {_fmt(trigger_dn)} con cierre."
            if trigger_up is not None and trigger_dn is not None
            else "Sin dirección clara. Espera una ruptura con cierre y volumen."
        )
        narrative = (
            f"Estructura {smc.get('structure', 'mixta')}, precio en {pd_state.get('zone', 'equilibrio')}. "
            f"Arriba de {_fmt(trigger_up)} el plan largo apunta a {_fmt(long_plan['target'] if long_plan else None)}"
            f" (R:R {_fmt(long_plan['rr'] if long_plan else None)}). "
            f"Abajo de {_fmt(trigger_dn)} el corto apunta a {_fmt(short_plan['target'] if short_plan else None)}"
            f" (R:R {_fmt(short_plan['rr'] if short_plan else None)})."
        )
        reasons = [
            f"Estructura {smc.get('structure', 'mixta')} sin sesgo limpio",
            f"Ruptura arriba {_fmt(trigger_up)} · abajo {_fmt(trigger_dn)}",
            f"HTF: {htf_alignment} ({htf_txt})",
            f"Sesión: {active['name'] if active else 'ninguna activa'} · ATR {_fmt(atr)}",
            f"Confianza {conf}% · spread {_fmt(spread)}",
        ]
        return {
            "time": quote.get("time"),
            "tf": tf,
            "price": _r(price),
            "state": "neutral",
            "bias": "neutral",
            "direction": None,
            "confidence": conf,
            "quality": grade,
            "tradeable": False,
            "headline": headline,
            "narrative": narrative,
            "entry": None,
            "invalid": None,
            "target": None,
            "rr": None,
            "risk": None,
            "risk_per_lot": None,
            "zone": None,
            "historial": None,
            "catalogo": catalogo_setups(),
            "setup": {
                "name": "Ruptura bilateral",
                "grade": grade,
                "score": conf,
                "validado": False,
                "historial": None,
            },
            "htf": {
                "alignment": htf_alignment,
                "direction": htf_dir,
                "vote": vote,
                "items": htf_items,
            },
            "confluence": {"score": conf, "items": conf_items},
            "warnings": warnings,
            "spread": {"value": _r(spread), "points": spread_points, "ratio": _r(spread_ratio, 3), "ok": spread_ok},
            "liquidity": {"above": above[:4], "below": below[:4]},
            "scenario": {
                "kind": "bilateral",
                "favored": favored,
                "long": long_plan,
                "short": short_plan,
            },
            "target_label": None,
            "reasons": reasons,
            "levels": {"rangeHigh": pd_state.get("high"), "rangeLow": pd_state.get("low")},
            "session": {"name": active["name"] if active else "Sin sesión activa", "in_window": in_window},
            "updated": quote.get("ny_time"),
            "disclaimer": "Analista local basado en reglas. No es consejo financiero.",
        }

    # ---------------------------------------------------------- especialista
    # El setup que toca ahora se contrasta con su historial medido en oro:
    # solo lo validado (muestra suficiente y R medio positivo) se da por operable.
    is_long = direction == "long"
    setup_name = "Retroceso a order block" if zone_is_ob else "Retroceso a FVG" if zone else "Referencia EMA/swing"
    if (is_long and sweep_long) or (not is_long and sweep_short):
        setup_name = "Barrido + reversión"
    elif (is_long and sweep_short) or (not is_long and sweep_long):
        setup_name += " (barrido en contra)"
    elif disp_fresh:
        setup_name += " + desplazamiento"

    if zone is None:
        setup_name = "Sin zona"

    historial = evaluar_setup(setup_name) if zone is not None else None
    validado = bool(historial and historial.get("seguro"))
    setup_motivo = ""
    if zone is not None and not validado:
        if historial is None:
            setup_motivo = "no tiene historial medido"
        elif historial.get("estado") == "muestra_baja":
            setup_motivo = f"solo tiene {historial['n']} trades medidos (muestra baja, aún sin validar)"
        else:
            setup_motivo = "no tiene ventaja medida"
        warnings.append(f"Setup no operable: {setup_motivo}")

    # ---------------------------------------------------------- estado
    # P1.2: factores binarios de confluencia (lista cerrada)
    es_long = direction == "long"
    dir_zona = "bull" if es_long else "bear"
    minimo_factores = MIN_FACTORES if min_factores is None else int(min_factores)

    def _cerca_de_precio(z: dict) -> bool:
        try:
            mid = (float(z["top"]) + float(z["bottom"])) / 2
        except Exception:
            return False
        return abs(mid - price) <= 2.0 * atr

    estructura_alineada = bool(
        direction is not None
        and (
            (es_long and bias_txt == "alcista" and smc.get("structure") == "HH/HL")
            or (not es_long and bias_txt == "bajista" and smc.get("structure") == "LH/LL")
        )
    )
    ob_fresco = bool(
        direction is not None
        and any(
            str(b.get("dir")) == dir_zona
            and str(b.get("status")) == "fresca"
            and _cerca_de_precio(b)
            for b in (smc.get("orderBlocks") or [])
        )
    )
    fvg_abierto = bool(
        direction is not None
        and any(
            str(z.get("dir")) == dir_zona
            and str(z.get("status")) != "mitigada"
            and _cerca_de_precio(z)
            for z in (smc.get("fvgs") or [])
        )
    )
    liquidez_barrida = bool(
        direction is not None
        and sweep_fresh
        and ((es_long and sweep_long) or (not es_long and sweep_short))
    )
    rsi_val = smc.get("rsi")
    try:
        rsi_num = float(rsi_val) if rsi_val is not None else None
    except Exception:
        rsi_num = None
    momentum_rsi = bool(
        rsi_num is not None
        and ((es_long and rsi_num >= 55.0) or (not es_long and rsi_num <= 45.0))
    )
    atr_favorable = bool(atr > 0 and spread_ok and spread_ratio <= 0.06)
    htf_a_favor = bool(htf_alignment == "a favor")

    factores_activos = {
        "estructura_alineada": estructura_alineada,
        "ob_fresco": ob_fresco,
        "fvg_abierto": fvg_abierto,
        "liquidez_barrida": liquidez_barrida,
        "momentum_rsi": momentum_rsi,
        "atr_favorable": atr_favorable,
        "htf_a_favor": htf_a_favor,
    }
    factores = [
        {"key": k, "label": label, "active": bool(factores_activos.get(k))}
        for k, label in FACTORES_CONFLUENCIA
    ]
    n_factores = sum(1 for f in factores if f["active"])

    dist_entry = abs(price - entry) if entry is not None else None
    tradeable = bool(
        validado
        and spread_ok
        and rr is not None
        and rr >= 1.0
        and dist_entry <= 2.2 * atr
        and conf >= 58
        and n_factores >= minimo_factores
    )
    if conf < 58:
        warnings.append("Confluencia baja: mejor no operar")
    if (
        validado
        and spread_ok
        and rr is not None
        and rr >= 1.0
        and dist_entry is not None
        and dist_entry <= 2.2 * atr
        and conf >= 58
        and n_factores < minimo_factores
    ):
        warnings.append(
            f"Confluencia insuficiente: {n_factores} de {len(factores)} factores activos "
            f"(mínimo {minimo_factores})"
        )
    if inside and tradeable:
        state = "listo"
        headline = (
            f"{'Zona de compra' if is_long else 'Zona de venta'} activa en {_fmt(entry)}. "
            f"Invalida {'por debajo' if is_long else 'por encima'} de {_fmt(invalid)}."
        )
        narrative = (
            f"El precio está dentro de la zona {'de demanda' if is_long else 'de oferta'} "
            f"y la estructura es {bias_txt}. Objetivo en {_fmt(target)} ({target_label}), R:R {_fmt(rr)}."
        )
    elif zone is not None and not validado:
        # El especialista no propone setups sin muestra suficiente o sin ventaja:
        # aunque haya zona, se deja pasar hasta que el setup esté probado.
        state = "esperar"
        headline = f"Setup «{setup_name}» {setup_motivo}: no lo doy por operable. Esperar."
        narrative = (
            f"La estructura es {bias_txt} y hay una zona {'de demanda' if is_long else 'de oferta'} "
            f"en {_fmt(entry)}, pero el setup {setup_motivo}. El especialista solo opera setups probados "
            f"(al menos {MIN_MUESTRA} trades medidos y R medio positivo), así que aquí no se propone entrada."
        )
    elif inside:
        state = "esperar"
        headline = f"Zona activa pero sin filtros: espera confirmación en {_fmt(entry)}."
        narrative = (
            "El precio está en la zona, pero la confluencia o el R:R no alcanzan el mínimo. "
            + ("Spread alto. " if not spread_ok else "")
            + "Mejor dejar pasar que forzar la entrada."
        )
    elif zone is None:
        state = "esperar"
        headline = "Sin zona OB/FVG operable ahora mismo. Esperar."
        narrative = (
            f"La estructura es {bias_txt} ({smc.get('structure', 'mixta')}), pero no hay order block "
            f"ni FVG fresco al alcance. La medición de 12 meses muestra que operar sin zona no aporta, "
            f"así que no se propone plan hasta que se forme una."
        )
    else:
        state = "esperar"
        verb = "baje" if is_long else "suba"
        headline = f"{'Compra' if is_long else 'Vende'} solo si el precio {verb} a {_fmt(entry)}. Por ahora, esperar."
        narrative = (
            f"La estructura es {bias_txt} ({smc.get('structure', 'mixta')}) y el precio está en "
            f"{pd_state.get('zone', 'equilibrio')}. Hay una zona {'de demanda' if is_long else 'de oferta'} "
            f"en {_fmt(entry)}; el stop va en {_fmt(invalid)} y el primer objetivo en {_fmt(target)}."
        )

    # ---------------------------------------------------------- motivos
    if last_event:
        reasons.insert(
            0,
            f"{last_event['type']} {'alcista' if last_event['dir'] == 'up' else 'bajista'} "
            f"en {_fmt(last_event.get('level'))} (fuerza {_fmt(last_event.get('strength'))} ATR)",
        )
    if htf_items:
        reasons.insert(
            1,
            f"HTF {htf_alignment}: " + " · ".join(f"{i['tf']} {i['bias']}" for i in htf_items),
        )
    if sweep_fresh and last_sweep:
        reasons.insert(
            2,
            f"Barrido de {'máximos' if last_sweep['type'] == 'high' else 'mínimos'} "
            f"en {_fmt(last_sweep.get('level'))}",
        )
    reasons.append(f"Sesión: {active['name'] if active else 'ninguna activa'} · ATR {_fmt(atr)}")
    reasons.append(f"R:R {_fmt(rr)} · confianza {conf}% · {grade}")
    # recortar duplicados y quedarnos con 5
    clean_reasons = []
    for r in reasons:
        if r not in clean_reasons:
            clean_reasons.append(r)
    reasons = clean_reasons[:5]

    risk_per_lot = None
    try:
        contract = float(config.get("contract_size") or 0)
        tick_size = float(config.get("tick_size") or 0.01)
        tick_value = float(config.get("tick_value") or 1.0)
        per_price_unit = contract if contract > 0 else tick_value / tick_size
        risk_per_lot = risk * per_price_unit
        # USDJPY cotiza en yenes: el riesgo por lote hay que pasarlo a USD.
        sym = str(quote.get("symbol") or "")
        if sym.endswith("JPY") and price:
            risk_per_lot = risk_per_lot / price
    except Exception:
        pass

    return {
        "time": quote.get("time"),
        "tf": tf,
        "price": _r(price),
        "state": state,
        "bias": bias_txt,
        "direction": direction,
        "confidence": conf,
        "quality": grade,
        "tradeable": tradeable,
        "headline": headline,
        "narrative": narrative,
        "entry": _r(entry),
        "invalid": _r(invalid),
        "target": _r(target),
        "target_label": target_label,
        "rr": _r(rr),
        "risk": _r(risk),
        "risk_per_lot": _r(risk_per_lot),
        "zone": {
            "dir": "bull" if is_long else "bear",
            "top": _r(zone["top"]) if zone else None,
            "bottom": _r(zone["bottom"]) if zone else None,
            "status": zone.get("status") if zone else None,
            "type": zone_type,
        },
        "setup": {
            "name": setup_name,
            "grade": grade,
            "score": conf,
            "validado": validado,
            "historial": historial,
        },
        "historial": historial,
        "catalogo": catalogo_setups(),
        "htf": {
            "alignment": htf_alignment,
            "direction": htf_dir,
            "vote": vote,
            "items": htf_items,
        },
        "confluence": {
            "score": conf,
            "items": conf_items,
            "factors": factores,
            "count": n_factores,
            "required": minimo_factores,
        },
        "warnings": warnings,
        "spread": {"value": _r(spread), "points": spread_points, "ratio": _r(spread_ratio, 3), "ok": spread_ok},
        "liquidity": {"above": above[:4], "below": below[:4]},
        "reasons": reasons,
        "levels": {
            "rangeHigh": pd_state.get("high"),
            "rangeLow": pd_state.get("low"),
            "eq": pd_state.get("eq"),
            "pos": pd_state.get("pos"),
            "zone": pd_state.get("zone"),
        },
        "session": {
            "name": active["name"] if active else "Sin sesión activa",
            "in_window": in_window,
            "remaining_min": active.get("remaining_min") if active else None,
            "next": next_ev.get("label"),
            "next_min": next_ev.get("minutes"),
        },
        "updated": quote.get("ny_time"),
        "disclaimer": "Analista local basado en reglas. No es consejo financiero.",
    }
