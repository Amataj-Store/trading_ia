"""Mide el coste de la primera descarga M5 por simbolo."""
import time
import MetaTrader5 as mt5

if not mt5.initialize():
    raise SystemExit(f"initialize fallo: {mt5.last_error()}")

for sym in ["XAUUSD", "EURUSD", "NAS100", "US500", "US30", "XAGUSD"]:
    if not mt5.symbol_select(sym, True):
        print(sym, "no existe", flush=True)
        continue
    for count in (99999, 20000, 5000, 700):
        t = time.time()
        rates = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_M5, 0, count)
        n = 0 if rates is None else len(rates)
        print(f"{sym} count={count} -> {n} en {time.time()-t:.2f}s", flush=True)
        if n:
            break

mt5.shutdown()
