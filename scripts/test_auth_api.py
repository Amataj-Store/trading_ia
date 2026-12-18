"""Pruebas de protección del backend de OroDesk.

Requiere el servidor arrancado (por defecto http://127.0.0.1:8800):
    python scripts/test_auth_api.py

Comprueba:
  - /api/health sin token devuelve exactamente {"ok": true}.
  - Sin token, las rutas /api/* responden 401.
  - Con un JWT válido de un usuario existente, responden 200.
  - Un JWT de un usuario borrado responde 401.
  - /ws: sin token (o con token inválido) se cierra sin enviar datos;
    con el token como primer mensaje recibe ticks.

Crea un usuario temporal y lo borra al terminar (no toca usuarios reales).
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BASE = (os.environ.get("ORODESK_TEST_BASE") or "http://127.0.0.1:8800").rstrip("/")
WS_BASE = BASE.replace("https://", "wss://").replace("http://", "ws://") + "/ws?symbol=XAUUSD&tf=5m"

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    tag = "PASS" if cond else "FAIL"
    print(f"  [{tag}] {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(name)


def http(method: str, path: str, token: str | None = None, body: dict | None = None, timeout: float = 15):
    req = urllib.request.Request(BASE + path, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = raw.decode("utf-8", "replace")
        return e.code, payload, dict(e.headers)


async def ws_no_auth() -> tuple[bool, str]:
    import websockets

    t0 = time.monotonic()
    try:
        async with websockets.connect(WS_BASE, open_timeout=5) as ws:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=7.5)
                return False, f"recibió datos sin token: {str(msg)[:60]!r}"
            except websockets.exceptions.ConnectionClosed as e:
                dt = time.monotonic() - t0
                return dt <= 6.5, f"cerrado sin datos en {dt:.2f}s (code={e.code})"
    except Exception as e:
        return False, f"error de conexión: {e}"


async def ws_bad_token() -> tuple[bool, str]:
    import websockets

    try:
        async with websockets.connect(WS_BASE, open_timeout=5) as ws:
            await ws.send(json.dumps({"type": "auth", "token": "no.es.un.jwt"}))
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=4.0)
                return False, f"recibió datos con token inválido: {str(msg)[:60]!r}"
            except websockets.exceptions.ConnectionClosed as e:
                return True, f"cerrado (code={e.code})"
    except Exception as e:
        return False, f"error de conexión: {e}"


async def ws_valid(token: str) -> tuple[bool, str]:
    import websockets

    try:
        async with websockets.connect(WS_BASE, open_timeout=5) as ws:
            await ws.send(json.dumps({"type": "auth", "token": token}))
            raw = await asyncio.wait_for(ws.recv(), timeout=8.0)
            data = json.loads(raw)
            ok = isinstance(data, dict) and data.get("type") == "tick" and "quote" in data
            return ok, f"recibido type={data.get('type') if isinstance(data, dict) else '?'}"
    except Exception as e:
        return False, f"error: {e}"


def db_delete_user(user_id: int) -> None:
    from engine.accounts import DB_PATH

    with sqlite3.connect(str(DB_PATH)) as c:
        c.execute("DELETE FROM password_resets WHERE user_id = ?", (int(user_id),))
        c.execute("DELETE FROM usage_ledger WHERE user_id = ?", (int(user_id),))
        c.execute("DELETE FROM rate_limits WHERE bucket = ?", (f"user:{int(user_id)}",))
        c.execute("DELETE FROM users WHERE id = ?", (int(user_id),))
        c.commit()


def main() -> int:
    print(f"Pruebas de auth del backend contra {BASE}")
    stamp = int(time.time() * 1000)
    email = f"test_auth_{stamp}@orodesk.local"
    password = "TestAuth2026!"
    user_id = None
    token = None
    try:
        status, data, _ = http("POST", "/api/auth/register", body={"email": email, "password": password})
        check("registro de usuario temporal (201)", status == 201 and bool((data or {}).get("access_token")), f"status={status}")
        if status != 201:
            print("No se puede continuar sin usuario de prueba.")
            return 1
        token = data["access_token"]
        user_id = int(data["user"]["id"])

        # 1) health público y mínimo
        status, data, _ = http("GET", "/api/health")
        check("/api/health sin token -> 200", status == 200, f"status={status}")
        check('/api/health devuelve solo {"ok": true}', data == {"ok": True}, f"body={data}")

        # 2) sin token -> 401
        protected = [
            "/api/symbols",
            "/api/config",
            "/api/quote",
            "/api/candles?tf=5m&limit=5",
            "/api/sessions",
            "/api/levels",
            "/api/smc?tf=5m",
            "/api/fractal?tf=5m",
            "/api/analyst?tf=5m",
            "/api/context?tf=5m",
            "/api/auth/me",
            "/api/replay?tf=5m",
        ]
        for path in protected:
            status, data, headers = http("GET", path)
            ok = status == 401 and isinstance(data, dict) and data.get("error") == "unauthorized"
            check(f"sin token {path} -> 401", ok, f"status={status}")

        # 401 incluye WWW-Authenticate
        _, _, headers = http("GET", "/api/symbols")
        check("401 incluye WWW-Authenticate: Bearer", "Bearer" in (headers.get("WWW-Authenticate") or headers.get("www-authenticate") or ""))

        # 3) con token -> 200
        for path in ("/api/symbols", "/api/config", "/api/quote", "/api/candles?tf=5m&limit=5", "/api/auth/me"):
            status, data, _ = http("GET", path, token=token)
            check(f"con token {path} -> 200", status == 200, f"status={status}")
        status, data, _ = http("GET", "/api/auth/me", token=token)
        check("/api/auth/me devuelve el usuario", status == 200 and (data or {}).get("user", {}).get("email") == email, f"user={(data or {}).get('user', {}).get('email')}")

        # Token inválido -> 401
        status, _, _ = http("GET", "/api/symbols", token="invalido.token.falso")
        check("token inválido -> 401", status == 401, f"status={status}")

        # 4) /ws
        ok, detail = asyncio.run(ws_no_auth())
        check("/ws sin token se cierra sin datos", ok, detail)
        ok, detail = asyncio.run(ws_bad_token())
        check("/ws con token inválido se cierra sin datos", ok, detail)
        ok, detail = asyncio.run(ws_valid(token))
        check("/ws con token como primer mensaje recibe tick", ok, detail)

        # 5) recuperación de contraseña por correo (forgot / reset)
        from urllib.parse import parse_qs, urlparse

        new_password = "TestReset2026!"
        status, data, _ = http("POST", "/api/auth/forgot", body={"email": email})
        msg_generic = (data or {}).get("message", "") if isinstance(data, dict) else ""
        check(
            "forgot sin token -> 200 con mensaje genérico",
            status == 200 and isinstance(data, dict) and data.get("ok") is True and bool(msg_generic),
            f"status={status}",
        )
        reset_token = None
        if isinstance(data, dict) and data.get("reset_url"):
            q = parse_qs(urlparse(data["reset_url"]).query)
            reset_token = (q.get("reset") or [None])[0]
            check(
                "forgot en local sin SMTP devuelve enlace ?reset=<token>",
                bool(reset_token),
                f"delivery={data.get('delivery')}",
            )
        if not reset_token:
            from engine.accounts import create_password_reset

            created = create_password_reset(email)
            reset_token = (created or {}).get("token")
            check("token de recuperación obtenido para la prueba", bool(reset_token))

        status, data2, _ = http("POST", "/api/auth/forgot", body={"email": "no_existe_" + email})
        check(
            "forgot con correo inexistente -> 200 y mismo mensaje sin enlace",
            status == 200 and isinstance(data2, dict) and data2.get("message") == msg_generic and not data2.get("reset_url"),
            f"status={status}",
        )

        status, data, _ = http("POST", "/api/auth/reset", body={"token": "invalido-token-1234567890", "password": new_password})
        check(
            "reset con token inválido -> 400 invalid_token",
            status == 400 and isinstance(data, dict) and data.get("error") == "invalid_token",
            f"status={status}",
        )

        status, data, _ = http("POST", "/api/auth/reset", body={"token": reset_token, "password": "corta"})
        check(
            "reset con contraseña corta -> 400 password_too_short",
            status == 400 and isinstance(data, dict) and data.get("error") == "password_too_short",
            f"status={status}",
        )

        status, data, _ = http("POST", "/api/auth/reset", body={"token": reset_token, "password": new_password})
        check(
            "reset válido -> 200 con sesión nueva",
            status == 200 and isinstance(data, dict) and data.get("ok") is True and bool(data.get("access_token")),
            f"status={status}",
        )

        status, data, _ = http("POST", "/api/auth/reset", body={"token": reset_token, "password": "OtraClave2026!"})
        check(
            "reusar enlace de recuperación -> 400",
            status == 400 and isinstance(data, dict) and data.get("error") in ("token_used", "invalid_token"),
            f"status={status} error={(data or {}).get('error')}",
        )

        status, _, _ = http("POST", "/api/auth/login", body={"email": email, "password": password})
        check("login con contraseña vieja -> 401", status == 401, f"status={status}")
        status, data, _ = http("POST", "/api/auth/login", body={"email": email, "password": new_password})
        check(
            "login con contraseña nueva -> 200",
            status == 200 and isinstance(data, dict) and bool(data.get("access_token")),
            f"status={status}",
        )

        from engine.accounts import create_password_reset as _create_reset

        expired = _create_reset(email, now=time.time() - 7200, ttl=60)
        status, data, _ = http(
            "POST", "/api/auth/reset", body={"token": (expired or {}).get("token", ""), "password": "OtraClave2026!"}
        )
        check(
            "enlace caducado -> 400 token_expired",
            status == 400 and isinstance(data, dict) and data.get("error") == "token_expired",
            f"status={status} error={(data or {}).get('error')}",
        )

        # 6) usuario borrado: el JWT deja de valer
        db_delete_user(user_id)
        user_id = None
        status, _, _ = http("GET", "/api/symbols", token=token)
        check("JWT de usuario borrado -> 401", status == 401, f"status={status}")
    finally:
        if user_id is not None:
            try:
                db_delete_user(user_id)
            except Exception as e:
                print("  (no se pudo borrar el usuario temporal:", e, ")")

    print()
    if FAILS:
        print(f"FALLOS ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("OK: todas las comprobaciones pasan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
