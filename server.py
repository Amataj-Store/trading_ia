"""Servidor local de OroDesk: multi-activo (oro, plata, forex, índices) + SMC + sesiones + analista + usuarios/créditos."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import mimetypes
import os
import smtplib
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, time as dtime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote as urlquote
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
NY = ZoneInfo("America/New_York")


def _load_dotenv() -> None:
    """Carga ROOT/.env (NVIDIA_API_KEY, ADMIN_TOKEN, JWT_SECRET...) sin pisar el entorno."""
    path = ROOT / ".env"
    if not path.exists():
        return
    try:
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


_load_dotenv()

from engine.accounts import (  # noqa: E402
    AccountError,
    JWT_TTL,
    authenticate,
    create_access_token,
    create_password_reset,
    debit_credit,
    decode_access_token,
    get_user_by_id,
    hit_rate_limit,
    init_db,
    refill_user,
    reset_due_credits,
    reset_password,
)
from engine.analyst import build_analyst  # noqa: E402
from engine.data import DEFAULT_SYMBOL, MarketData, SYMBOL_NAMES, TF_RULES  # noqa: E402
from engine.fractal import detect_fractal, ny_box  # noqa: E402
from engine.levels import build_levels  # noqa: E402
from engine.llm_narrative import humanize_with_meta  # noqa: E402
from engine.llm_chat import ask_blocking  # noqa: E402
from engine.medidor import sma_stats  # noqa: E402
from engine.sessions import build_sessions  # noqa: E402
from engine.smc import compute_smc  # noqa: E402

_stores: dict[str, MarketData] = {}
_stores_lock = threading.Lock()
log = logging.getLogger("orodesk.server")


def get_store(symbol: str) -> MarketData:
    symbol = (symbol or DEFAULT_SYMBOL).upper()
    if symbol not in SYMBOL_NAMES:
        symbol = DEFAULT_SYMBOL
    with _stores_lock:
        s = _stores.get(symbol)
        if s is None:
            s = MarketData(symbol=symbol)
            _stores[symbol] = s
    return s


store = get_store(DEFAULT_SYMBOL)
init_db()


async def _credits_reset_loop() -> None:
    """Cron en segundo plano: reinicia créditos free (diario) y pro (mensual)."""
    while True:
        try:
            await asyncio.sleep(30)
            changed = await asyncio.to_thread(reset_due_credits)
            if changed:
                log.info("créditos reiniciados: %s usuarios", changed)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("credits reset loop")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    await asyncio.to_thread(reset_due_credits)
    task = asyncio.create_task(_credits_reset_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        for s in _stores.values():
            try:
                s.shutdown()
            except Exception:
                pass


app = FastAPI(title="OroDesk", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_cache_web(request, call_next):
    """HTML/JS/CSS siempre frescos: tras actualizar el panel no quedan versiones viejas en caché."""
    resp = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


# ---------------------------------------------------------------- auth / rate limit middleware

def _bearer_token(request: Request) -> str | None:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return None


def _unauthorized(detail: str = "Token requerido (Authorization: Bearer <token>)."):
    return JSONResponse(
        status_code=401,
        content={"error": "unauthorized", "detail": detail},
        headers={"WWW-Authenticate": "Bearer"},
    )


_PUBLIC_API_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/forgot",
    "/api/auth/reset",
    "/api/health",
}


@app.middleware("http")
async def api_auth_mw(request: Request, call_next):
    """Todas las rutas /api/* exigen JWT válido de un usuario existente.

    Excepciones: login, registro y health (para saber si el server está vivo).
    """
    path = request.url.path.rstrip("/") or "/"
    if not path.startswith("/api/") or path in _PUBLIC_API_PATHS:
        return await call_next(request)
    payload = decode_access_token(_bearer_token(request))
    if not payload:
        return _unauthorized()
    try:
        uid = int(payload["sub"])
    except Exception:
        return _unauthorized()
    user = await asyncio.to_thread(get_user_by_id, uid)
    if not user:
        return _unauthorized("Usuario no encontrado.")
    request.state.user = user
    request.state.jwt = payload
    return await call_next(request)


def _rate_bucket(request: Request) -> str:
    payload = decode_access_token(_bearer_token(request))
    if payload and payload.get("sub"):
        return f"user:{payload['sub']}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


@app.middleware("http")
async def rate_limit_mw(request: Request, call_next):
    """Máximo 30 requests/minuto por usuario (o por IP si no hay JWT) en todos los /api.

    También aplica a /admin/*: sin esto el refill se podía intentar sin límite
    (fuerza bruta del X-Admin-Token). En admin el bucket siempre es por IP.
    """
    path = request.url.path
    if not (path.startswith("/api/") or path.startswith("/admin/")):
        return await call_next(request)
    bucket = f"ip:{request.client.host}" if path.startswith("/admin/") else _rate_bucket(request)
    allowed, retry_after, _count = await asyncio.to_thread(hit_rate_limit, bucket)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"error": "rate_limited", "detail": "Máximo 30 requests por minuto por usuario."},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)


_cache: dict[str, tuple[float, object]] = {}


def cached(key: str, ttl: float, fn):
    now = time.time()
    item = _cache.get(key)
    if item and now - item[0] < ttl:
        return item[1]
    value = fn()
    _cache[key] = (now, value)
    return value


def get_sessions(days: int = 10, symbol: str = DEFAULT_SYMBOL):
    def build():
        df = get_store(symbol).analysis_frame("5m", 22000)
        return build_sessions(df, days=days, past_days=45)

    return cached(f"sessions:{symbol}:{days}", 20, build)


def get_levels(symbol: str = DEFAULT_SYMBOL):
    def build():
        df = get_store(symbol).analysis_frame("5m", 16000)
        return build_levels(df, get_sessions(10, symbol))

    return cached(f"levels:{symbol}", 20, build)


def _resample_frame(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.resample(rule, label="left", closed="left", origin="start_day").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    return out.dropna(subset=["open", "high", "low", "close"])


def htf_snapshot(df5: pd.DataFrame) -> dict:
    """Sesgo de temporalidades mayores, calculado desde el frame M5."""
    out = {}
    for name, rule in (("15m", "15min"), ("1h", "1h"), ("4h", "4h")):
        d = _resample_frame(df5, rule)
        if d.empty:
            continue
        s = compute_smc(d.tail(600), swing=3, max_bars=600)
        out[name] = {
            "bias": s.get("bias"),
            "score": s.get("score"),
            "trend": s.get("trend"),
            "structure": s.get("structure"),
            "atr": s.get("atr"),
            "ema50": s.get("ema50"),
            "ema200": s.get("ema200"),
        }
    return out


def get_context(tf: str = "5m", symbol: str = DEFAULT_SYMBOL):
    s = get_store(symbol)

    def build():
        t0 = time.time()
        quote = s.quote()
        df = s.analysis_frame(tf, 1800)
        df5 = s.analysis_frame("5m", 22000)
        smc = compute_smc(df, swing=5, max_bars=1600)
        smc["fvgs"] = smc.get("fvgs") or []
        # El analista solo ve FVG "fresca", igual que la medición que respalda el
        # historial de setups (scripts/mide_analista.py filtra fvgs a fresca).
        # Sin esto, una FVG "tocada" podía activar un setup «validado» que nunca
        # se midió así y el plan se daba por probado sin serlo.
        smc_analyst = {
            **smc,
            "fvgs": [z for z in (smc.get("fvgs") or []) if str(z.get("status", "")).lower() == "fresca"],
        }
        htf = htf_snapshot(df5)
        sessions = get_sessions(10, symbol)
        levels = get_levels(symbol)
        fractal = detect_fractal(df5.tail(5000), fractal_len=3)
        box = ny_box(df5, days=12, fixed_sl=10.0 if symbol == "XAUUSD" else None)
        analyst = build_analyst(smc_analyst, sessions, levels, quote, s.config(), tf, htf=htf)
        return {
            "ok": True,
            "symbol": symbol,
            "tf": tf,
            "quote": quote,
            "config": s.config(),
            "sessions": sessions,
            "levels": levels,
            "smc": smc,
            "htf": htf,
            "analyst": analyst,
            "fractal": fractal,
            "box": box,
            "build_ms": int((time.time() - t0) * 1000),
            "server_time": datetime.now(NY).strftime("%H:%M:%S"),
        }

    return cached(f"context:{symbol}:{tf}", 12, build)


# ---------------------------------------------------------------- usuarios / créditos

class AuthBody(BaseModel):
    email: str
    password: str


class ForgotBody(BaseModel):
    email: str


class ResetBody(BaseModel):
    token: str
    password: str


class RefillBody(BaseModel):
    credits: int = Field(ge=0, le=1_000_000)
    plan: str | None = None


def _auth_payload(user: dict) -> dict:
    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "expires_in": JWT_TTL,
        "user": user,
    }


@app.post("/api/auth/register", status_code=201)
def auth_register(body: AuthBody):
    try:
        user = register_user(body.email, body.password)
    except AccountError as e:
        return JSONResponse(status_code=e.status, content={"error": e.code, **e.extra})
    return _auth_payload(user)


@app.post("/api/auth/login")
def auth_login(body: AuthBody):
    user = authenticate(body.email, body.password)
    if not user:
        return JSONResponse(
            status_code=401,
            content={"error": "invalid_credentials", "detail": "Email o contraseña incorrectos."},
        )
    return _auth_payload(user)


_FORGOT_GENERIC = (
    "Si ese correo tiene cuenta en OroDesk, te enviamos un enlace para restablecer la contraseña. "
    "Revisa también la carpeta de spam."
)


def _smtp_config() -> dict | None:
    """Configuración SMTP por entorno. Sin SMTP_HOST no se intenta enviar."""
    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host:
        return None
    try:
        port = int((os.environ.get("SMTP_PORT") or "587").strip())
    except ValueError:
        port = 587
    tls = (os.environ.get("SMTP_TLS") or "").strip().lower()
    if not tls:
        tls = "ssl" if port == 465 else "starttls" if port == 587 else "none"
    if tls not in ("ssl", "starttls", "none"):
        tls = "starttls"
    username = (os.environ.get("SMTP_USER") or "").strip()
    password = os.environ.get("SMTP_PASS") or ""
    sender = (os.environ.get("SMTP_FROM") or username or "no-reply@orodesk.local").strip()
    return {
        "host": host,
        "port": port,
        "tls": tls,
        "username": username,
        "password": password,
        "sender": sender,
    }


def _send_reset_email(to_email: str, link: str) -> bool:
    """Envía el enlace al correo del usuario. True si el servidor SMTP lo aceptó."""
    cfg = _smtp_config()
    if not cfg:
        return False
    msg = EmailMessage()
    msg["From"] = cfg["sender"]
    msg["To"] = to_email
    msg["Subject"] = "Recupera tu contraseña de OroDesk"
    msg.set_content(
        "Hola:\n\n"
        "Recibimos una solicitud para restablecer la contraseña de tu cuenta de OroDesk.\n"
        "Abre este enlace en los próximos 60 minutos para elegir una nueva:\n\n"
        f"{link}\n\n"
        "Si no fuiste tú, ignora este mensaje: tu contraseña no cambia.\n\n"
        "OroDesk: análisis técnico del oro. No envía órdenes ni es consejo financiero.\n"
    )
    try:
        if cfg["tls"] == "ssl":
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=15)
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=15)
        with server:
            if cfg["tls"] == "starttls":
                server.ehlo()
                server.starttls()
                server.ehlo()
            if cfg["username"]:
                server.login(cfg["username"], cfg["password"])
            server.send_message(msg)
        return True
    except Exception as exc:
        log.warning("SMTP: no se pudo enviar el correo de recuperación (%s)", type(exc).__name__)
        return False


def _reset_link(token: str, request: Request) -> str:
    base = (os.environ.get("ORODESK_PUBLIC_URL") or str(request.base_url)).rstrip("/")
    return f"{base}/?reset={urlquote(token)}"


@app.post("/api/auth/forgot")
async def auth_forgot(body: ForgotBody, request: Request):
    """Pide un enlace de recuperación. Respuesta siempre genérica (no filtra cuentas).

    Con SMTP configurado (SMTP_HOST/PORT/USER/PASS/FROM/TLS) el enlace se envía
    solo al correo registrado. Sin SMTP o si falla el envío, en local (127.0.0.1)
    se devuelve `reset_url` y se registra en el log como fallback de desarrollo.
    """
    generic = {"ok": True, "message": _FORGOT_GENERIC}
    reset = await asyncio.to_thread(create_password_reset, body.email)
    if not reset:
        return generic
    link = _reset_link(reset["token"], request)
    sent = await asyncio.to_thread(_send_reset_email, reset["email"], link)
    if sent:
        return {**generic, "delivery": "email"}
    host = (request.client.host if request.client else "") or ""
    local = host in ("127.0.0.1", "::1", "localhost", "testclient")
    dev_ok = (os.environ.get("ORODESK_DEV_RESET") or "1").strip().lower() not in ("0", "false", "no")
    log.warning("Recuperación de contraseña sin SMTP para %s: revisa el enlace generado en local.", reset["email"])
    if local and dev_ok:
        return {**generic, "delivery": "local_link", "reset_url": link}
    return {**generic, "delivery": "unavailable"}


@app.post("/api/auth/reset")
def auth_reset(body: ResetBody):
    details = {
        "invalid_token": "El enlace de recuperación no es válido. Pide uno nuevo.",
        "token_expired": "El enlace caducó (60 minutos). Pide uno nuevo.",
        "token_used": "Ese enlace ya se usó. Pide uno nuevo.",
        "password_too_short": "La contraseña necesita al menos 8 caracteres.",
        "password_too_long": "La contraseña es demasiado larga.",
    }
    try:
        user = reset_password(body.token, body.password)
    except AccountError as e:
        return JSONResponse(
            status_code=e.status,
            content={"error": e.code, "detail": details.get(e.code, "No se pudo cambiar la contraseña."), **e.extra},
        )
    return {"ok": True, "message": "Contraseña actualizada. Ya puedes entrar.", **_auth_payload(user)}


@app.get("/api/auth/me")
def auth_me(request: Request):
    payload = decode_access_token(_bearer_token(request))
    if not payload:
        return _unauthorized()
    try:
        user = get_user_by_id(int(payload["sub"]))
    except Exception:
        user = None
    if not user:
        return _unauthorized("Usuario no encontrado.")
    return {"user": user}


@app.post("/admin/users/{email}/refill")
def admin_refill(email: str, body: RefillBody, request: Request):
    expected = (os.environ.get("ADMIN_TOKEN") or "").strip()
    if not expected:
        return JSONResponse(
            status_code=503,
            content={"error": "admin_not_configured", "detail": "Define ADMIN_TOKEN en el entorno."},
        )
    got = (request.headers.get("x-admin-token") or "").strip()
    if not got or not hmac.compare_digest(got, expected):
        return JSONResponse(status_code=403, content={"error": "forbidden"})
    try:
        user = refill_user(email, body.credits, body.plan)
    except AccountError as e:
        return JSONResponse(status_code=e.status, content={"error": e.code, **e.extra})
    if not user:
        return JSONResponse(status_code=404, content={"error": "user_not_found"})
    return {"ok": True, "user": user}


_FALLBACK_WARNING = "Análisis humanizado no disponible ahora; se muestra la versión del motor."


def _template_with_warning(analyst: dict) -> dict:
    out = {**analyst}
    warns = list(out.get("warnings") or [])
    if _FALLBACK_WARNING not in warns:
        warns.append(_FALLBACK_WARNING)
    out["warnings"] = warns
    return out


def _credit_headers(plan: str, credits: int, used: int = 0) -> dict:
    return {
        "X-Credits": str(max(0, int(credits))),
        "X-Plan": plan,
        "X-Credits-Used": "1" if used else "0",
    }


def _credits_exhausted(analyst_tpl: dict, ctx: dict, plan: str, analyst_only: bool):
    base = dict(analyst_tpl) if analyst_only else {**ctx, "analyst": dict(analyst_tpl)}
    base["error"] = "credits_exhausted"
    base["plan"] = plan
    return JSONResponse(status_code=402, content=base, headers=_credit_headers(plan, 0))


async def _serve_human(request: Request, ctx: dict, endpoint: str, analyst_only: bool, response: Response):
    """Flujo human=1: auth (middleware) → créditos → LLM → descuento atómico + ledger."""
    user = getattr(request.state, "user", None)
    if not user:
        return _unauthorized()
    analyst_tpl = ctx.get("analyst") or {}
    plan = user.get("plan", "free")
    if int(user.get("credits") or 0) <= 0:
        return _credits_exhausted(analyst_tpl, ctx, plan, analyst_only)
    out_analyst, meta = await humanize_with_meta(ctx)
    if not meta.get("ok"):
        # LLM caído: no se cobra crédito y se devuelve la plantilla con warning.
        tpl = _template_with_warning(analyst_tpl)
        response.headers.update(_credit_headers(plan, user.get("credits") or 0))
        return tpl if analyst_only else {**ctx, "analyst": tpl}
    if meta.get("cached"):
        # Texto ya generado (mismo state): no se descuenta crédito.
        response.headers.update(_credit_headers(plan, user.get("credits") or 0))
        return out_analyst if analyst_only else {**ctx, "analyst": out_analyst}
    charged = await asyncio.to_thread(
        debit_credit,
        user["id"],
        endpoint,
        int(meta.get("prompt_tokens") or 0),
        int(meta.get("completion_tokens") or 0),
    )
    if not charged:
        # Otro request concurrente agotó los créditos mientras se generaba el texto.
        return _credits_exhausted(analyst_tpl, ctx, plan, analyst_only)
    fresh = await asyncio.to_thread(get_user_by_id, user["id"])
    credits = fresh["credits"] if fresh else max(0, int(user.get("credits") or 0) - 1)
    response.headers.update(_credit_headers(fresh.get("plan", plan) if fresh else plan, credits, used=1))
    return out_analyst if analyst_only else {**ctx, "analyst": out_analyst}


class ChatIn(BaseModel):
    q: str = Field(min_length=1, max_length=400)
    tf: str = "5m"
    symbol: str = DEFAULT_SYMBOL
    history: list[dict] = Field(default_factory=list, max_length=8)


@app.post("/api/analyst/chat")
async def analyst_chat(request: Request, response: Response, body: ChatIn):
    """Chat 1 a 1 con el analista: 1 crédito por respuesta. Sin créditos → 402; el gráfico sigue libre."""
    user = getattr(request.state, "user", None)
    if not user:
        return _unauthorized()
    plan = user.get("plan", "free")
    if int(user.get("credits") or 0) <= 0:
        return JSONResponse(
            status_code=402,
            content={"error": "credits_exhausted", "plan": plan},
            headers=_credit_headers(plan, 0),
        )
    ctx = await asyncio.to_thread(get_context, body.tf, body.symbol)
    out = await asyncio.to_thread(ask_blocking, body.q.strip(), ctx, body.history)
    if not out.get("ok"):
        # Modelo caído o sin clave: no se cobra y el cliente usa sus respuestas locales.
        response.headers.update(_credit_headers(plan, user.get("credits") or 0))
        return {"ok": False, "error": out.get("error")}
    charged = await asyncio.to_thread(
        debit_credit, user["id"], "/api/analyst/chat",
        int(out.get("prompt_tokens") or 0), int(out.get("completion_tokens") or 0),
    )
    if not charged:
        return JSONResponse(status_code=402, content={"error": "credits_exhausted", "plan": plan}, headers=_credit_headers(plan, 0))
    fresh = await asyncio.to_thread(get_user_by_id, user["id"])
    credits = fresh["credits"] if fresh else max(0, int(user.get("credits") or 0) - 1)
    response.headers.update(_credit_headers(fresh.get("plan", plan) if fresh else plan, credits, used=1))
    return {"ok": True, "answer": out["answer"]}


@app.get("/api/symbols")
def symbols():
    """Lista de activos disponibles (solo MT5 + HistData para XAUUSD)."""
    return {
        "symbols": [
            {"symbol": s, "name": n, "hist": s == DEFAULT_SYMBOL}
            for s, n in SYMBOL_NAMES.items()
        ],
        "default": DEFAULT_SYMBOL,
    }


@app.get("/api/health")
def health():
    """Público y mínimo: solo confirma que el servidor está vivo."""
    return {"ok": True}


@app.get("/api/config")
def config(symbol: str = DEFAULT_SYMBOL):
    return get_store(symbol).config()


@app.get("/api/quote")
def quote(symbol: str = DEFAULT_SYMBOL):
    return get_store(symbol).quote()


@app.get("/api/candles")
def candles(tf: str = "5m", limit: int = 1200, before: int | None = None, start: int | None = None, end: int | None = None, symbol: str = DEFAULT_SYMBOL):
    return get_store(symbol).get_candles(tf=tf, limit=limit, before=before, start=start, end=end)


_stats_cache: dict[str, tuple[float, dict]] = {}
_STATS_TTL = 600  # 10 min: el cálculo es pesado y las cifras no cambian por segundos


@app.get("/api/stats")
def stats(days: int = 120, symbol: str = DEFAULT_SYMBOL):
    """Estadísticas de la regla SMA (toque/retest por sesión) sobre M5 reciente."""
    days = max(30, min(days, 720))
    key = f"{symbol}:{days}"
    hit = _stats_cache.get(key)
    if hit and time.time() - hit[0] < _STATS_TTL:
        return hit[1]
    cs = get_store(symbol).get_candles(tf="5m", limit=min(100000, days * 288)).get("candles") or []
    if not cs:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Sin datos M5."})
    df = pd.DataFrame(cs)
    df.index = pd.to_datetime(df["time"], unit="s", utc=True)
    out = sma_stats(df)
    out["symbol"] = symbol
    out["dias_pedidos"] = days
    if out.get("ok"):
        _stats_cache[key] = (time.time(), out)
    return out


@app.get("/api/sessions")
def sessions(days: int = 10, symbol: str = DEFAULT_SYMBOL):
    return get_sessions(days, symbol)


@app.get("/api/levels")
def levels(symbol: str = DEFAULT_SYMBOL):
    return get_levels(symbol)


@app.get("/api/smc")
def smc(tf: str = "5m", swing: int = 5, limit: int = 1600, symbol: str = DEFAULT_SYMBOL):
    df = get_store(symbol).analysis_frame(tf, max(300, min(limit, 4000)))
    out = compute_smc(df, swing=max(2, min(swing, 20)), max_bars=min(limit, 4000))
    out["fvgs"] = out.get("fvgs") or []
    return {"symbol": symbol, "tf": tf, "swing": swing, **out}


@app.get("/api/fractal")
def fractal(tf: str = "5m", symbol: str = DEFAULT_SYMBOL):
    s = get_store(symbol)
    df = s.analysis_frame(tf, 5000)
    out = detect_fractal(df, fractal_len=3)
    out["box"] = ny_box(s.analysis_frame("5m", 22000), days=12, fixed_sl=10.0 if symbol == "XAUUSD" else None)
    out["symbol"] = symbol
    out["tf"] = tf
    return out


@app.get("/api/analyst")
async def analyst(request: Request, response: Response, tf: str = "5m", symbol: str = DEFAULT_SYMBOL, human: bool = False):
    ctx = await asyncio.to_thread(get_context, tf, symbol)
    if not human:
        return ctx["analyst"]
    return await _serve_human(request, ctx, "/api/analyst", True, response)


@app.get("/api/context")
async def context(request: Request, response: Response, tf: str = "5m", symbol: str = DEFAULT_SYMBOL, human: bool = False):
    ctx = await asyncio.to_thread(get_context, tf, symbol)
    if not human:
        return ctx
    return await _serve_human(request, ctx, "/api/context", False, response)


@app.get("/api/replay")
def replay(tf: str = "5m", around: int | None = None, context: int = 500, future: int = 500, symbol: str = DEFAULT_SYMBOL):
    """Devuelve velas alrededor de un instante para el modo replay."""
    s = get_store(symbol)
    if around is None:
        around = int(time.time())
    ctx = min(max(context, 50), 3000)
    fut = min(max(future, 50), 3000)
    if tf == "1m":
        ctx, fut = min(ctx, 1200), min(fut, 1200)
    span = 300 * (1 if tf == "1m" else 5)
    past_data = s.get_candles(tf=tf, limit=ctx, before=around)
    fut_data = s.get_candles(
        tf=tf,
        limit=min(fut + 200, 5000),
        start=around + 1,
        end=around + fut * span + 900,
    )
    candles = (past_data.get("candles") or []) + (fut_data.get("candles") or [])[:fut]
    return {
        "symbol": symbol,
        "tf": tf,
        "around": around,
        "candles": candles,
        "count": len(candles),
        "source": past_data.get("source"),
    }


def _frame_from_candles(candles: list[dict]) -> pd.DataFrame:
    if not candles:
        return pd.DataFrame()
    df = pd.DataFrame(candles)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df.set_index("time").sort_index()


def _replay_quote(df: pd.DataFrame, at: int, config: dict) -> dict:
    """Cotización sintética del instante `at`, calculada solo con velas pasadas."""
    last = df.iloc[-1]
    nd = int(config.get("digits") or 2)
    mid = round(float(last["close"]), nd)
    point = float(config.get("point") or 0.01)
    spread = float(config.get("spread_points") or 10) * point
    now = datetime.fromtimestamp(at, timezone.utc)
    now_ny = now.astimezone(NY)
    day_start = pd.Timestamp(
        datetime.combine(now_ny.date(), dtime(0, 0), tzinfo=NY)
    ).tz_convert("UTC")
    today = df[df.index >= day_start]
    prev = df[df.index < day_start]
    ref = df[df.index <= pd.Timestamp(at - 86400, unit="s", tz="UTC")]
    ref_close = float(ref["close"].iloc[-1]) if len(ref) else float(df["close"].iloc[0])
    change = mid - ref_close
    return {
        "symbol": config.get("symbol") or "XAUUSD",
        "name": config.get("display_symbol") or "Oro",
        "bid": round(mid - spread / 2, nd),
        "ask": round(mid + spread / 2, nd),
        "mid": mid,
        "spread": round(spread, nd),
        "spread_points": round(spread / point, 0),
        "time": int(df.index[-1].timestamp()),
        "server_time": now.isoformat(),
        "ny_time": now_ny.strftime("%H:%M:%S"),
        "day_open": round(float(today["open"].iloc[0]), nd) if len(today) else None,
        "day_high": round(float(today["high"].max()), nd) if len(today) else None,
        "day_low": round(float(today["low"].min()), nd) if len(today) else None,
        "prev_close": round(float(prev["close"].iloc[-1]), nd) if len(prev) else None,
        "change": round(change, nd),
        "change_pct": round(change / ref_close * 100, 2) if ref_close else None,
        "live": False,
        "source": "Replay histórico",
        "stale": 0,
        "replay": True,
    }


@app.get("/api/replay/context")
def replay_context(tf: str = "5m", at: int | None = None, symbol: str = DEFAULT_SYMBOL):
    """Contexto (SMC, sesiones, niveles y analista) tal como se veía en `at`."""
    s = get_store(symbol)
    if at is None:
        at = int(time.time())
    t0 = time.time()
    now = datetime.fromtimestamp(at, timezone.utc)
    data5 = s.get_candles(tf="5m", limit=22000, end=at)
    df5 = _frame_from_candles(data5.get("candles") or [])
    if df5.empty:
        return JSONResponse(status_code=404, content={"ok": False, "error": "Sin datos en ese instante."})
    sessions = build_sessions(df5, now=now, days=10, past_days=45)
    levels = build_levels(df5, sessions, now=now)
    box = ny_box(df5, now=now, days=12, fixed_sl=10.0 if symbol == "XAUUSD" else None)
    fractal = detect_fractal(df5.tail(3000), fractal_len=3)
    if tf == "5m":
        dfa = df5
    else:
        data_tf = s.get_candles(tf=tf, limit=1800, end=at)
        dfa = _frame_from_candles(data_tf.get("candles") or [])
        if dfa.empty:
            dfa = df5
    smc = compute_smc(dfa, swing=5, max_bars=1600)
    smc["fvgs"] = smc.get("fvgs") or []
    # Igual que get_context: el analista solo opera FVG "fresca" (la medición
    # de mide_analista.py filtra fvgs a fresca); la respuesta sigue mostrando
    # todas las FVG para el gráfico.
    smc_analyst = {
        **smc,
        "fvgs": [z for z in (smc.get("fvgs") or []) if str(z.get("status", "")).lower() == "fresca"],
    }
    htf = htf_snapshot(df5)
    cfg = s.config()
    quote = _replay_quote(df5, at, cfg)
    analyst = build_analyst(smc_analyst, sessions, levels, quote, cfg, tf, htf=htf)
    return {
        "ok": True,
        "symbol": symbol,
        "tf": tf,
        "at": at,
        "quote": quote,
        "config": cfg,
        "sessions": sessions,
        "levels": levels,
        "smc": smc,
        "htf": htf,
        "analyst": analyst,
        "fractal": fractal,
        "box": box,
        "build_ms": int((time.time() - t0) * 1000),
        "server_time": now.astimezone(NY).strftime("%H:%M:%S"),
    }


@app.websocket("/ws")
async def ws(websocket: WebSocket, symbol: str = DEFAULT_SYMBOL, tf: str = "5m"):
    """Cotización en vivo. El token llega como primer mensaje, nunca en la URL.

    Si el primer mensaje no trae un JWT válido de un usuario existente en 5 s,
    se cierra la conexión sin enviar ningún dato.
    """
    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        await _ws_close(websocket, 4401, "auth timeout")
        return
    except Exception:
        await _ws_close(websocket, 4401, "auth required")
        return
    token = None
    try:
        msg = json.loads(raw)
        if isinstance(msg, dict):
            token = msg.get("token") or msg.get("access_token")
        elif isinstance(msg, str):
            token = msg
    except Exception:
        token = raw.strip() or None
    payload = decode_access_token(token)
    user = None
    if payload:
        try:
            user = await asyncio.to_thread(get_user_by_id, int(payload["sub"]))
        except Exception:
            user = None
    if not user:
        await _ws_close(websocket, 4401, "unauthorized")
        return
    s = get_store(symbol)
    tf = tf if tf in TF_RULES else "5m"
    try:
        while True:
            q = await asyncio.to_thread(s.quote)
            bar = await asyncio.to_thread(s.live_bar, tf)
            await websocket.send_json(
                {
                    "type": "tick",
                    "symbol": symbol,
                    "quote": q,
                    "bar": bar,
                    "ny_time": datetime.now(NY).strftime("%H:%M:%S"),
                }
            )
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        pass
    except Exception:
        await _ws_close(websocket, 1011, "stream error")


async def _ws_close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except Exception:
        pass


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/favicon.svg")
def favicon():
    return FileResponse(WEB / "favicon.svg")


mimetypes.add_type("image/webp", ".webp")
app.mount("/css", StaticFiles(directory=WEB / "css"), name="css")
app.mount("/js", StaticFiles(directory=WEB / "js"), name="js")
app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")
app.mount("/img", StaticFiles(directory=WEB / "img"), name="img")
