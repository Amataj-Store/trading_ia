"""Narrativa humanizada del analista con un LLM (NVIDIA NIM, OpenAI-compatible).

`humanize(context)` recibe el contexto del analista (build_analyst + smc) y
devuelve el mismo diccionario del analista con headline/narrative/reasons/warnings
reescritos por el modelo. Los campos numéricos (entry, invalid, target, rr,
confidence, ...) NUNCA se tocan: siempre vienen del motor de reglas.

El LLM es opcional: sin clave, timeout, rate limit, error HTTP o JSON inválido
se devuelven las plantillas actuales del motor (fallback). El servidor usa
`humanize_with_meta` para saber si el LLM respondió (y cobrar crédito solo si
respondió) y cuántos tokens consumió.

Cache en memoria 120 s por símbolo/timeframe: solo se llama al LLM si el
`state` del analista cambió o expiró el cache.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import time

import requests

log = logging.getLogger("orodesk.llm")

_BASE_URL = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
NVIDIA_URL = _BASE_URL + "/chat/completions"
MODEL = os.environ.get("ORODESK_LLM_MODEL", "deepseek-ai/deepseek-v4.1-flash")
FALLBACK_MODELS = [
    m.strip()
    for m in os.environ.get(
        "ORODESK_LLM_FALLBACK_MODELS", "qwen/qwen4-35b-a3b"
    ).split(",")
    if m.strip()
]
CACHE_TTL = 120.0
TIMEOUT = (5.0, 25.0)
MAX_WORDS = 140
MAX_REASONS = 5
MAX_WARNINGS = 6

_SYSTEM_PROMPT = """Eres un trader profesional de oro (XAUUSD) que le escribe un análisis rápido a un colega por chat.

Recibes un JSON con los datos que calculó el motor de reglas (analista + SMC). REGLAS ESTRICTAS:
1. Escribe SOLO con los datos del JSON: niveles, barridos, BOS/CHoCH, zona (order block/FVG), sesión, sesgo HTF, RSI, factores de confluencia y escenarios. PROHIBIDO inventar números, niveles, horas o indicadores que no estén en los datos (MACD, Bollinger, etc. NO existen en el motor; no los menciones).
2. PROHIBIDO decir que ves la gráfica, que observas velas o que "el precio está dibujando" algo que no esté en los datos. No inventes contexto.
3. Estructura del campo "narrative": (a) qué está haciendo el precio ahora mismo según los datos, (b) la zona clave y por qué, (c) escenario principal con trigger (entrada o ruptura) e invalidación, (d) riesgo/sesión si aplica.
4. Tono directo, de colega experto, sin relleno, sin frases de robot ("El análisis técnico indica que...", "Es importante recordar que...", "En el contexto actual..."). Español neutro latino.
5. "narrative": máximo 140 palabras, un solo párrafo.
6. "reasons": máximo 5, una línea cada una, con datos concretos del JSON (niveles, condiciones, ATR, spread, sesión, HTF). No repitas el narrative literalmente.
7. "warnings": avisos relevantes en una línea cada uno (máx 4), basados en los avisos/razones del motor; puede ser [].
8. Si el estado es "neutral", el escenario principal es bilateral: usa scenario.long y scenario.short (trigger, stop, target, rr). Si hay dirección, usa entry como trigger/entrada, invalid como invalidación/stop, target como objetivo y rr. Si el estado es "fuera", dilo y usa session.next/next_min si están.
9. No prometas resultados, no des órdenes de compra/venta imperativas y no digas que ejecutas operaciones.
10. Devuelve SOLO JSON válido, sin markdown ni texto extra, con exactamente este schema:
{"headline": str, "narrative": str, "reasons": [str], "warnings": [str]}"""

_dead_models: set[str] = set()
_CACHE: dict[str, dict] = {}
_LOCKS: dict[str, asyncio.Lock] = {}


def _models() -> list[str]:
    out: list[str] = []
    for m in [MODEL, *FALLBACK_MODELS]:
        if m and m not in out:
            out.append(m)
    return out


def _api_key() -> str | None:
    for name in ("NVIDIA_API_KEY", "NVIDIA_NIM_API_KEY"):
        v = (os.environ.get(name) or "").strip()
        if v:
            return v
    return None


def _split(context: dict) -> tuple[dict, dict, dict]:
    ctx = context if isinstance(context, dict) else {}
    smc = ctx.get("smc") if isinstance(ctx.get("smc"), dict) else {}
    if isinstance(ctx.get("analyst"), dict):
        return ctx, ctx["analyst"], smc
    analyst = {k: v for k, v in ctx.items() if k != "smc"}
    return ctx, analyst, smc


def _pick(d: dict, keys: tuple[str, ...]) -> dict:
    return {k: d.get(k) for k in keys if d.get(k) is not None}


def _build_payload(context: dict, analyst: dict, smc: dict) -> dict:
    ctx = context or {}
    return {
        "simbolo": ctx.get("symbol") or analyst.get("symbol"),
        "timeframe": ctx.get("tf") or analyst.get("tf"),
        "precio_actual": analyst.get("price") if analyst.get("price") is not None else smc.get("price"),
        "estado_motor": analyst.get("state"),
        "sesgo": analyst.get("bias"),
        "direccion": analyst.get("direction"),
        "confianza": analyst.get("confidence"),
        "calidad": analyst.get("quality"),
        "operable": analyst.get("tradeable"),
        "plan": {
            "entrada_trigger": analyst.get("entry"),
            "invalidacion_stop": analyst.get("invalid"),
            "objetivo": analyst.get("target"),
            "objetivo_label": analyst.get("target_label"),
            "rr": analyst.get("rr"),
            "riesgo": analyst.get("risk"),
            "riesgo_por_lote": analyst.get("risk_per_lot"),
        },
        "zona": analyst.get("zone"),
        "setup": analyst.get("setup"),
        "htf": analyst.get("htf"),
        "confluencia": analyst.get("confluence"),
        "niveles_rango": analyst.get("levels"),
        "liquidez": analyst.get("liquidity"),
        "sesion": analyst.get("session"),
        "spread": analyst.get("spread"),
        "escenario_bilateral": analyst.get("scenario"),
        "razones_motor": analyst.get("reasons") or [],
        "avisos_motor": analyst.get("warnings") or [],
        "plantilla_motor": {
            "headline": analyst.get("headline"),
            "narrative": analyst.get("narrative"),
        },
        "smc": {
            "estructura": smc.get("structure"),
            "sesgo": smc.get("bias"),
            "score": smc.get("score"),
            "tendencia": smc.get("trend"),
            "atr": smc.get("atr"),
            "rsi": smc.get("rsi"),
            "ema50": smc.get("ema50"),
            "ema200": smc.get("ema200"),
            "eventos_bos_choch": (smc.get("events") or [])[-4:],
            "barridos": (smc.get("sweeps") or [])[-4:],
            "order_blocks": [
                _pick(b, ("dir", "top", "bottom", "status", "strength", "event_type"))
                for b in (smc.get("orderBlocks") or [])[:4]
            ],
            "fvgs": [
                _pick(f, ("dir", "top", "bottom", "status", "strength"))
                for f in (smc.get("fvgs") or [])[:4]
            ],
            "liquidez_eq": smc.get("liquidity") or [],
            "swings": (smc.get("swings") or [])[-6:],
            "premium_descuento": smc.get("premiumDiscount"),
        },
    }


def _one_line(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()


def _limit_words(text: str, max_words: int = MAX_WORDS) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    cut = " ".join(words[:max_words]).rstrip(",;:")
    if not cut.endswith((".", "!", "?")):
        cut += "…"
    return cut


def _parse_json_object(text: str):
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        try:
            obj = json.loads(s[i : j + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _validate(obj) -> dict | None:
    if not isinstance(obj, dict):
        return None
    headline, narrative = obj.get("headline"), obj.get("narrative")
    reasons, warnings = obj.get("reasons"), obj.get("warnings")
    if not isinstance(headline, str) or not isinstance(narrative, str):
        return None
    if not isinstance(reasons, list) or not isinstance(warnings, list):
        return None
    headline = _one_line(headline)[:260]
    narrative = _limit_words(_one_line(narrative), MAX_WORDS)
    reasons = [_one_line(x) for x in reasons if isinstance(x, str) and _one_line(x)][:MAX_REASONS]
    warnings = [_one_line(x) for x in warnings if isinstance(x, str) and _one_line(x)][:MAX_WARNINGS]
    if not headline or not narrative or not reasons:
        return None
    return {"headline": headline, "narrative": narrative, "reasons": reasons, "warnings": warnings}


def _call_llm(payload: dict) -> dict:
    """Llamada bloqueante al endpoint OpenAI-compatible. Se ejecuta en un hilo."""
    key = _api_key()
    if not key:
        return {"ok": False, "error": "no_api_key", "prompt_tokens": 0, "completion_tokens": 0, "model": None}
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {
            "role": "user",
            "content": "Datos del motor (JSON):\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        },
    ]
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    last_err = "llm_error"
    last_model = None
    for model in _models():
        if model in _dead_models:
            continue
        last_model = model
        body = {"model": model, "messages": messages, "temperature": 0.25, "max_tokens": 3000}
        if "qwen" in model.lower():
            # Qwen razona por defecto (tarda ~20 s más y gasta miles de tokens); para
            # este texto corto no hace falta y lo desactivamos.
            body["chat_template_kwargs"] = {"enable_thinking": False}
        try:
            r = requests.post(NVIDIA_URL, headers=headers, json=body, timeout=TIMEOUT)
        except requests.Timeout:
            last_err = "timeout"
            continue
        except requests.RequestException:
            last_err = "request_error"
            continue
        if r.status_code in (404, 410):
            # Modelo retirado / inexistente en el proveedor: probar el siguiente.
            _dead_models.add(model)
            last_err = f"model_unavailable_{r.status_code}"
            continue
        if r.status_code == 429:
            return {"ok": False, "error": "rate_limit", "prompt_tokens": 0, "completion_tokens": 0, "model": model}
        if r.status_code != 200:
            last_err = f"http_{r.status_code}"
            continue
        try:
            data = r.json()
            usage = data.get("usage") or {}
            content = (data["choices"][0]["message"].get("content") or "")
        except Exception:
            last_err = "bad_response"
            continue
        clean = _validate(_parse_json_object(content))
        if not clean:
            last_err = "invalid_json"
            continue
        return {
            "ok": True,
            "data": clean,
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "model": model,
        }
    return {"ok": False, "error": last_err, "prompt_tokens": 0, "completion_tokens": 0, "model": last_model}


def _cache_key(ctx: dict, analyst: dict) -> str:
    symbol = ctx.get("symbol") or "XAUUSD"
    tf = ctx.get("tf") or analyst.get("tf") or "5m"
    return f"{symbol}:{tf}"


def _meta(ok: bool, cached: bool, model, prompt_tokens: int = 0, completion_tokens: int = 0, error=None) -> dict:
    return {
        "ok": ok,
        "cached": cached,
        "model": model,
        "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
        "error": error,
    }


async def humanize_with_meta(context: dict) -> tuple[dict, dict]:
    """Devuelve (analyst_con_texto, meta). meta.ok=False => fallback plantillas."""
    ctx, analyst_raw, smc = _split(context)
    analyst = copy.deepcopy(analyst_raw) if isinstance(analyst_raw, dict) else {}
    state = analyst.get("state")
    key = _cache_key(ctx, analyst)

    hit = _CACHE.get(key)
    if hit and hit.get("state") == state and (time.monotonic() - hit["ts"]) < CACHE_TTL:
        return copy.deepcopy(hit["out"]), _meta(True, True, hit.get("model"))

    lock = _LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _CACHE.get(key)
        if hit and hit.get("state") == state and (time.monotonic() - hit["ts"]) < CACHE_TTL:
            return copy.deepcopy(hit["out"]), _meta(True, True, hit.get("model"))
        payload = _build_payload(ctx, analyst, smc)
        res = await asyncio.to_thread(_call_llm, payload)
        if not res.get("ok"):
            log.warning("humanize: fallback a plantillas (%s)", res.get("error"))
            return analyst, _meta(False, False, res.get("model"), error=res.get("error"))
        data = res["data"]
        out = copy.deepcopy(analyst)
        out["headline"] = data["headline"]
        out["narrative"] = data["narrative"]
        out["reasons"] = data["reasons"]
        out["warnings"] = data["warnings"]
        _CACHE[key] = {
            "ts": time.monotonic(),
            "state": state,
            "out": copy.deepcopy(out),
            "model": res.get("model"),
        }
        return out, _meta(
            True,
            False,
            res.get("model"),
            res.get("prompt_tokens") or 0,
            res.get("completion_tokens") or 0,
        )


async def humanize(context: dict) -> dict:
    """Contrato pedido: recibe el contexto (analyst + smc) y devuelve el analista humanizado."""
    out, _meta_info = await humanize_with_meta(context)
    return out


def clear_cache() -> None:
    """Utilidad para pruebas."""
    _CACHE.clear()
