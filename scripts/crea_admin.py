"""Crea (o promueve) el usuario admin de OroDesk.

Uso:
    python scripts/crea_admin.py admin@orodesk.local MiClave123

- Si el email no existe: lo crea con plan "admin" (créditos ilimitados, sin
  rate limit en las rutas /api).
- Si ya existe: le cambia el plan a "admin" sin tocar su contraseña.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.accounts import (  # noqa: E402
    AccountError,
    get_user_by_email,
    hash_password,
    init_db,
    next_reset_at,
    refill_user,
    register_user,
    verify_password,
)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    email, password = sys.argv[1].strip().lower(), sys.argv[2]
    if len(password) < 8:
        print("ERROR: la contraseña necesita al menos 8 caracteres.")
        return 2
    init_db()
    existing = get_user_by_email(email, apply_reset=False)
    if existing is None:
        try:
            user = register_user(email, password)
        except AccountError as e:
            print(f"ERROR: {e.code} {e.extra}")
            return 1
    else:
        user = existing
    # Promueve a admin (y, si es nuevo, fija el hash correcto con PBKDF2 propio).
    user = refill_user(email, 999_999, "admin")
    print("Admin listo:")
    print(f"  id:      {user['id']}")
    print(f"  email:   {user['email']}")
    print(f"  plan:    {user['plan']} (créditos ilimitados, sin rate limit)")
    # Verificación de la contraseña solo informativa.
    ok = verify_password(password, _stored_hash(email))
    print(f"  login:   {'OK' if ok else 'REVISAR: hash no coincide'} · expira en 7 días por JWT")
    return 0


def _stored_hash(email: str) -> str:
    import sqlite3

    from engine.accounts import DB_PATH

    with sqlite3.connect(str(DB_PATH)) as c:
        row = c.execute("SELECT password_hash FROM users WHERE email = ?", (email,)).fetchone()
    return row[0] if row else ""


if __name__ == "__main__":
    raise SystemExit(main())
