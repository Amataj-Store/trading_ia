"""Enumera simbolos reales de MT5 para validar la lista multi-activo."""
import re
import MetaTrader5 as mt5

if not mt5.initialize():
    raise SystemExit(f"initialize fallo: {mt5.last_error()}")

info = mt5.terminal_info()
print("terminal:", info.name if info else "?", "| connected:", info.connected if info else "?")
syms = mt5.symbols_get() or []
names = [s.name for s in syms]
print("total simbolos:", len(names))

pats = ["XAUUSD", "XAGUSD", "EURUSD", "GBPUSD", "USDJPY", "US30", "US500", "NAS100", "USTEC", "US100", "BTC", "BOOM", "CRASH"]
for p in pats:
    hits = [n for n in names if re.search(p, n, re.I)]
    print(f"{p}: {len(hits)} -> {hits[:12]}")

print("\n-- seleccion --")
for s in ["XAUUSD", "XAGUSD", "EURUSD", "GBPUSD", "USDJPY", "US30", "US500", "NAS100", "USTEC", "BTCUSD", "BTCUSD.a"]:
    ok = mt5.symbol_select(s, True)
    tick = mt5.symbol_info_tick(s) if ok else None
    print(s, "select:", ok, "| tick:", (tick.bid, tick.ask) if tick else None)

mt5.shutdown()
