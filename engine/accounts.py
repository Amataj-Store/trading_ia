"""Usuarios, créditos, JWT, ledger y rate limit en SQLite para OroDesk.

Sin dependencias externas: sqlite3 + hashlib (PBKDF2) + hmac (JWT HS256).
La base vive en data/orodesk.db (configurable con ORODESK_DB).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("ORODESK_DB", str(ROOT / "data" / "orodesk.db")))

PLAN_CREDITS = {"free": 20, "pro": 500, "admin": 999_999}
PLANS = ("free", "pro", "admin")
JWT_TTL = 7 * 24 * 3600  # 7 días
JWT_ALG = "HS256"
RATE_LIMIT = 30
RATE_WINDOW = 60
RESET_TTL = 3600  # 60 minutos para usar el enlace de recuperación
MAX_CREDITS_REFILL = 1_000_000

_db_lock = threading.Lock()
_secret: bytes | None = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro', 'admin')),
    credits INTEGER NOT NULL DEFAULT 20,
    credits_reset_at INTEGER,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    endpoint TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_credits INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_user_time ON usage_ledger(user_id, created_at);
CREATE TABLE IF NOT EXISTS rate_limits (
    bucket TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (bucket, window_start)
);
CREATE TABLE IF NOT EXISTS password_resets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    token_hash TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_pwreset_user ON password_resets(user_id);
"""


class AccountError(Exception):
    def __init__(self, status: int, code: str, **extra):
        super().__init__(code)
        self.status = status
        self.code = code
        self.extra = extra


@contextmanager
def _db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with _db_lock, _db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(_SCHEMA)
        _migrate_plan_check(conn)


def _migrate_plan_check(conn: sqlite3.Connection) -> None:
    """Bases creadas antes del plan admin traen CHECK (plan IN ('free','pro')).
    Se reconstruye la tabla conservando los datos si el CHECK no incluye 'admin'."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone()
    if not row or "admin" in (row["sql"] or ""):
        return
    conn.executescript(
        """
        BEGIN IMMEDIATE;
        ALTER TABLE users RENAME TO users_old;
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro', 'admin')),
            credits INTEGER NOT NULL DEFAULT 20,
            credits_reset_at INTEGER,
            created_at INTEGER NOT NULL
        );
        INSERT INTO users (id, email, password_hash, plan, credits, credits_reset_at, created_at)
            SELECT id, email, password_hash, plan, credits, credits_reset_at, created_at FROM users_old;
        DROP TABLE users_old;
        COMMIT;
        """
    )


# ---------------------------------------------------------------- password


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = str(stored).split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# ---------------------------------------------------------------- JWT HS256


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def jwt_secret() -> bytes:
    global _secret
    if _secret is not None:
        return _secret
    env = (os.environ.get("JWT_SECRET") or os.environ.get("ORODESK_JWT_SECRET") or "").strip()
    if env:
        _secret = env.encode("utf-8")
        return _secret
    # Fallback local persistente para que los tokens sobrevivan reinicios.
    path = DB_PATH.parent / ".jwt_secret"
    try:
        val = path.read_bytes().strip()
        if val:
            _secret = val
            return _secret
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    val = secrets.token_hex(32).encode("ascii")
    path.write_bytes(val)
    _secret = val
    return _secret


def create_access_token(user: dict, now: int | None = None) -> str:
    now = int(now if now is not None else time.time())
    header = {"alg": JWT_ALG, "typ": "JWT"}
    payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "plan": user["plan"],
        "iat": now,
        "exp": now + JWT_TTL,
    }
    head = _b64e(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{head}.{body}".encode("ascii")
    sig = hmac.new(jwt_secret(), signing_input, hashlib.sha256).digest()
    return f"{head}.{body}.{_b64e(sig)}"


def decode_access_token(token: str | None, now: int | None = None) -> dict | None:
    if not token or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    head, body, sig = parts
    try:
        header = json.loads(_b64d(head))
        if header.get("alg") != JWT_ALG:
            return None
        expected = hmac.new(jwt_secret(), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(sig)):
            return None
        payload = json.loads(_b64d(body))
    except Exception:
        return None
    now = int(now if now is not None else time.time())
    if not isinstance(payload, dict) or payload.get("exp") is None or int(payload["exp"]) <= now:
        return None
    if not payload.get("sub"):
        return None
    return payload


# ---------------------------------------------------------------- planes / reset


def plan_credits(plan: str) -> int:
    return PLAN_CREDITS.get(plan, PLAN_CREDITS["free"])


def next_reset_at(plan: str, now: float | None = None) -> int:
    """Próximo reinicio: diario 00:00 UTC para free; día 1 del mes 00:00 UTC para pro."""
    now = time.time() if now is None else float(now)
    dt = datetime.fromtimestamp(now, tz=timezone.utc)
    if plan == "pro":
        y, m = (dt.year + 1, 1) if dt.month == 12 else (dt.year, dt.month + 1)
        return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp())
    nxt = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc) + timedelta(days=1)
    return int(nxt.timestamp())


def public_user(row) -> dict:
    d = dict(row)
    return {
        "id": d["id"],
        "email": d["email"],
        "plan": d["plan"],
        "credits": int(d["credits"]),
        "credits_reset_at": d["credits_reset_at"],
        "created_at": d["created_at"],
    }


def _apply_due_reset(conn: sqlite3.Connection, row, now: int):
    """Reinicia créditos si credits_reset_at ya pasó (respaldo del cron)."""
    if row is None:
        return row
    reset_at = row["credits_reset_at"]
    if reset_at is not None and int(reset_at) <= now:
        plan = row["plan"]
        conn.execute(
            "UPDATE users SET credits = ?, credits_reset_at = ? WHERE id = ?",
            (plan_credits(plan), next_reset_at(plan, now), row["id"]),
        )
        return conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
    return row


def reset_due_credits(now: float | None = None) -> int:
    """Cron lógico: reinicia los créditos vencidos (free diario, pro mensual)."""
    now_i = int(time.time() if now is None else now)
    changed = 0
    with _db_lock, _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute(
                "SELECT id, plan FROM users WHERE credits_reset_at IS NOT NULL AND credits_reset_at <= ?",
                (now_i,),
            ).fetchall()
            for r in rows:
                conn.execute(
                    "UPDATE users SET credits = ?, credits_reset_at = ? WHERE id = ?",
                    (plan_credits(r["plan"]), next_reset_at(r["plan"], now_i), r["id"]),
                )
                changed += 1
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return changed


# ---------------------------------------------------------------- usuarios


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


def register_user(email: str, password: str) -> dict:
    email_n = normalize_email(email)
    if not email_n or len(email_n) > 254 or not _EMAIL_RE.match(email_n):
        raise AccountError(400, "invalid_email")
    if not isinstance(password, str) or len(password) < 8:
        raise AccountError(400, "password_too_short", min_length=8)
    if len(password) > 256:
        raise AccountError(400, "password_too_long")
    now = int(time.time())
    pw_hash = hash_password(password)
    with _db_lock, _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "INSERT INTO users (email, password_hash, plan, credits, credits_reset_at, created_at) "
                "VALUES (?, ?, 'free', ?, ?, ?)",
                (email_n, pw_hash, PLAN_CREDITS["free"], next_reset_at("free", now), now),
            )
            uid = cur.lastrowid
            conn.execute("COMMIT")
        except sqlite3.IntegrityError:
            conn.execute("ROLLBACK")
            raise AccountError(409, "email_taken")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    user = get_user_by_id(uid)
    return user


def get_user_by_id(user_id: int, apply_reset: bool = True) -> dict | None:
    now = int(time.time())
    with _db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if row is None:
            return None
        if apply_reset:
            row = _apply_due_reset(conn, row, now)
        return public_user(row)


def get_user_by_email(email: str, apply_reset: bool = True) -> dict | None:
    now = int(time.time())
    with _db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (normalize_email(email),)).fetchone()
        if row is None:
            return None
        if apply_reset:
            row = _apply_due_reset(conn, row, now)
        return public_user(row)


def authenticate(email: str, password: str) -> dict | None:
    email_n = normalize_email(email)
    with _db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email_n,)).fetchone()
        if row is None:
            return None
        if not verify_password(password or "", row["password_hash"]):
            return None
        row = _apply_due_reset(conn, row, int(time.time()))
        return public_user(row)


# ---------------------------------------------------------------- recuperación de contraseña


def _reset_token_hash(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def create_password_reset(email: str, now: float | None = None, ttl: int = RESET_TTL) -> dict | None:
    """Crea un token de un solo uso para el correo indicado.

    Devuelve {token, user_id, email, expires_in} o None si el correo no existe
    (el endpoint responde siempre lo mismo para no filtrar cuentas). El token
    en claro solo se devuelve aquí; en la base solo queda su hash SHA-256.
    """
    email_n = normalize_email(email)
    if not email_n:
        return None
    now_i = int(time.time() if now is None else now)
    raw = secrets.token_urlsafe(32)
    token_hash = _reset_token_hash(raw)
    with _db_lock, _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT id, email FROM users WHERE email = ?", (email_n,)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            # Un solo enlace vigente por usuario: los anteriores quedan usados.
            conn.execute(
                "UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                (now_i, row["id"]),
            )
            conn.execute(
                "INSERT INTO password_resets (user_id, token_hash, created_at, expires_at, used_at) "
                "VALUES (?, ?, ?, ?, NULL)",
                (row["id"], token_hash, now_i, now_i + max(60, int(ttl))),
            )
            conn.execute("DELETE FROM password_resets WHERE expires_at < ?", (now_i - 7 * 86400,))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return {"token": raw, "user_id": int(row["id"]), "email": row["email"], "expires_in": int(ttl)}


def reset_password(token: str, new_password: str, now: float | None = None) -> dict:
    """Valida el token y cambia la contraseña. Devuelve el usuario actualizado."""
    if not isinstance(token, str) or len(token) < 20:
        raise AccountError(400, "invalid_token")
    if not isinstance(new_password, str) or len(new_password) < 8:
        raise AccountError(400, "password_too_short", min_length=8)
    if len(new_password) > 256:
        raise AccountError(400, "password_too_long")
    now_i = int(time.time() if now is None else now)
    token_hash = _reset_token_hash(token)
    pw_hash = hash_password(new_password)
    with _db_lock, _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT * FROM password_resets WHERE token_hash = ?", (token_hash,)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                raise AccountError(400, "invalid_token")
            if row["used_at"] is not None:
                conn.execute("ROLLBACK")
                raise AccountError(400, "token_used")
            if int(row["expires_at"]) <= now_i:
                conn.execute("ROLLBACK")
                raise AccountError(400, "token_expired")
            uid = int(row["user_id"])
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (pw_hash, uid))
            conn.execute(
                "UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                (now_i, uid),
            )
            conn.execute("COMMIT")
        except AccountError:
            raise
        except Exception:
            conn.execute("ROLLBACK")
            raise
    user = get_user_by_id(uid, apply_reset=False)
    if user is None:
        raise AccountError(400, "invalid_token")
    return user


def refill_user(email: str, credits: int, plan: str | None = None) -> dict | None:
    if plan is not None and plan not in PLANS:
        raise AccountError(400, "invalid_plan", allowed=list(PLANS))
    if not isinstance(credits, int) or credits < 0 or credits > MAX_CREDITS_REFILL:
        raise AccountError(400, "invalid_credits")
    now = int(time.time())
    email_n = normalize_email(email)
    with _db_lock, _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email_n,)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            new_plan = plan or row["plan"]
            conn.execute(
                "UPDATE users SET credits = ?, plan = ?, credits_reset_at = ? WHERE id = ?",
                (credits, new_plan, next_reset_at(new_plan, now), row["id"]),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return get_user_by_id(row["id"], apply_reset=False)


# ---------------------------------------------------------------- créditos + ledger


def debit_credit(user_id: int, endpoint: str, prompt_tokens: int = 0, completion_tokens: int = 0) -> bool:
    """Descuenta 1 crédito atómicamente y registra el uso. False si no quedaban.
    Si el usuario tiene plan "admin", no se descuenta crédito ni se registra uso."""
    now = int(time.time())
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return False
            # Plan admin: sin descuento, sin ledger.
            if row["plan"] == "admin":
                conn.execute("COMMIT")
                return True
            row = _apply_due_reset(conn, row, now)
            cur = conn.execute(
                "UPDATE users SET credits = credits - 1 WHERE id = ? AND credits > 0",
                (int(user_id),),
            )
            if cur.rowcount == 0:
                conn.execute("ROLLBACK")
                return False
            conn.execute(
                "INSERT INTO usage_ledger (user_id, endpoint, prompt_tokens, completion_tokens, cost_credits, created_at) "
                "VALUES (?, ?, ?, ?, 1, ?)",
                (int(user_id), endpoint, int(prompt_tokens or 0), int(completion_tokens or 0), now),
            )
            conn.execute("COMMIT")
            return True
        except Exception:
            conn.execute("ROLLBACK")
            raise


def user_ledger(user_id: int, limit: int = 100) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, user_id, endpoint, prompt_tokens, completion_tokens, cost_credits, created_at "
            "FROM usage_ledger WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (int(user_id), int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- rate limit (SQLite)


def hit_rate_limit(bucket: str, now: float | None = None) -> tuple[bool, int, int]:
    """Ventana fija de 60 s. Devuelve (permitido, retry_after_s, conteo_en_ventana)."""
    now_f = time.time() if now is None else float(now)
    # Plan admin (bucket "user:<id>"): sin rate limit.
    if bucket.startswith("user:"):
        try:
            uid = int(bucket[5:])
            with _db_lock, _db() as conn:
                r = conn.execute("SELECT plan FROM users WHERE id = ?", (uid,)).fetchone()
                if r is not None and r["plan"] == "admin":
                    return True, 0, 0
        except Exception:
            pass
    window = int(now_f // RATE_WINDOW)
    retry_after = max(1, int((window + 1) * RATE_WINDOW - now_f))
    with _db_lock, _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM rate_limits WHERE window_start < ?", (window - 2,))
            conn.execute(
                "INSERT INTO rate_limits (bucket, window_start, count) VALUES (?, ?, 1) "
                "ON CONFLICT(bucket, window_start) DO UPDATE SET count = count + 1",
                (bucket, window),
            )
            row = conn.execute(
                "SELECT count FROM rate_limits WHERE bucket = ? AND window_start = ?", (bucket, window)
            ).fetchone()
            count = int(row["count"]) if row else 1
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return count <= RATE_LIMIT, retry_after, count
