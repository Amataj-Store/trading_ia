"""Datos por símbolo: HistData (solo XAUUSD) + MT5 en vivo.

- HistData: XAUUSD M5 2009-03 a 2025-12, índice UTC.
- MT5: últimos ~100.000 M5 (≈11 meses) para cualquier símbolo, se refresca
  cada pocos segundos.
- Se empalman por fecha; MT5 manda en el solape.
"""
from __future__ import annotations

import math
import threading
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

try:
    import MetaTrader5 as mt5
except Exception:  # pragma: no cover
    mt5 = None

NY = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
# Los servidores MT5 de esta cuenta van en hora de Europa del Este (EET/EEST).
SERVER_TZ = ZoneInfo("Europe/Kiev")
DEFAULT_SYMBOL = "XAUUSD"
# Histórico XAUUSD M5. La ruta por defecto es la del equipo de desarrollo
# (Windows); en otro equipo/VPS se sobreescribe con la variable de entorno
# ORODESK_HIST_PKL. Sin ese archivo, el sistema degrada a solo MT5 en vivo.
import os as _os

_HIST_PKL_ENV = _os.environ.get("ORODESK_HIST_PKL", "").strip()
if _HIST_PKL_ENV:
    PKL = Path(_HIST_PKL_ENV)
else:
    PKL = Path(r"E:\Proyectos IA\trading\oro\backtest-fractal\xauusd_m5_histdata.pkl")

# Activos disponibles. Solo XAUUSD tiene histórico HistData (pkl).
# El resto usa MT5 en vivo (últimos meses). Boom/Crash son de Deriv y BTC no
# existe en este terminal, así que no se ofrecen.
SYMBOL_NAMES = {
    "XAUUSD": "Oro",
    "XAGUSD": "Plata",
    "EURUSD": "Euro / Dólar",
    "GBPUSD": "Libra / Dólar",
    "USDJPY": "Dólar / Yen",
    "US30": "Dow Jones",
    "US500": "S&P 500",
    "NAS100": "Nasdaq 100",
}

# Precisión de respaldo si MT5 no responde al pedir symbol_info. Evita que
# forex/índices se formateen con los decimales del oro.
FALLBACK_INFO = {
    "XAUUSD": {"digits": 2, "point": 0.01, "trade_contract_size": 100.0},
    "XAGUSD": {"digits": 3, "point": 0.001, "trade_contract_size": 5000.0},
    "EURUSD": {"digits": 5, "point": 1e-05, "trade_contract_size": 100000.0},
    "GBPUSD": {"digits": 5, "point": 1e-05, "trade_contract_size": 100000.0},
    "USDJPY": {"digits": 3, "point": 0.001, "trade_contract_size": 100000.0},
    "US30": {"digits": 1, "point": 0.1, "trade_contract_size": 1.0},
    "US500": {"digits": 1, "point": 0.1, "trade_contract_size": 1.0},
    "NAS100": {"digits": 1, "point": 0.1, "trade_contract_size": 1.0},
}

TF_RULES = {
    "5m": None,
    "15m": "15min",
    "30m": "30min",
    "1h": "1h",
    "2h": "2h",
    "4h": "4h",
    "12h": "12h",
    "1d": "1D",
}
TF_ORDER = ["1m", "5m", "15m", "30m", "1h", "2h", "4h", "12h", "1d"]

# La API de MetaTrader5 no es thread-safe. Todas las llamadas pasan por este lock
# y `initialize()` se ejecuta una sola vez por proceso para evitar cuelgues.
_MT5_LOCK = threading.RLock()
_MT5_READY = False
_MT5_SHUTDOWN = False


def _r(x, nd=2):
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return round(float(x), nd)
    except Exception:
        return None


class MarketData:
    def __init__(self, symbol: str = DEFAULT_SYMBOL, pkl_path: Path | None = PKL):
        self.symbol = symbol
        self.pkl_path = pkl_path if (symbol == DEFAULT_SYMBOL) else None
        self.lock = threading.RLock()
        self.hist = self._load_hist(self.pkl_path)
        self.recent = pd.DataFrame()
        self._merged_cache = None
        self._resample_cache: dict[str, tuple[float, pd.DataFrame]] = {}
        self._m1 = None
        self._m1_ts = 0.0
        self._last_refresh = 0.0
        self._last_quote = None
        self._quote_ts = 0.0
        self.mt5_ok = False
        self.mt5_error = None
        self.digits = int(FALLBACK_INFO.get(symbol, {}).get("digits", 2))
        self.server_offset = None
        self._mt5_block_until = 0.0
        self._mt5_last_try = 0.0
        self._backfill_done = False
        self._backfill_try = 0.0
        self._init_mt5()
        if self.mt5_ok:
            self._fetch_recent(full=True)
        if self.recent.empty:
            self.recent = self.hist.tail(100000).copy() if len(self.hist) else pd.DataFrame()

    # ------------------------------------------------------------------ base
    def _name(self) -> str:
        return SYMBOL_NAMES.get(self.symbol, self.symbol)

    def _load_hist(self, path: Path | None) -> pd.DataFrame:
        if not path or not path.exists():
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        df = pd.read_pickle(path)
        idx = pd.DatetimeIndex(df.index)
        if idx.tz is None:
            idx = idx.tz_localize("UTC")
        else:
            idx = idx.tz_convert("UTC")
        df = df[["open", "high", "low", "close", "volume"]].astype("float64").copy()
        df.index = idx
        df.index.name = "time"
        df = df[~df.index.duplicated(keep="last")].sort_index()
        return df

    def _timed(self, fn, timeout=12.0):
        """Ejecuta una llamada a MT5 con límite de tiempo (la API puede colgarse)."""
        box = {}
        done = threading.Event()

        def run():
            try:
                box["value"] = fn()
            except Exception as e:  # pragma: no cover
                box["error"] = e
            finally:
                done.set()

        t = threading.Thread(target=run, daemon=True, name="mt5-call")
        t.start()
        if not done.wait(timeout):
            self._mt5_block_until = time.time() + 45
            self.mt5_error = f"MT5 sin respuesta ({int(timeout)}s)"
            return False, None
        if "error" in box:
            self.mt5_error = str(box["error"])
            return False, None
        return True, box.get("value")

    def _init_mt5(self):
        global _MT5_READY
        if mt5 is None:
            self.mt5_error = "MetaTrader5 no instalado"
            return
        if time.time() < self._mt5_block_until:
            return
        self._mt5_last_try = time.time()

        try:
            with _MT5_LOCK:
                if not _MT5_READY:
                    if not mt5.initialize():
                        raise RuntimeError(f"MT5 initialize: {mt5.last_error()}")
                    _MT5_READY = True
                if not mt5.symbol_select(self.symbol, True):
                    raise RuntimeError(f"symbol_select {self.symbol}: {mt5.last_error()}")
                tick = mt5.symbol_info_tick(self.symbol)
                si = mt5.symbol_info(self.symbol)
                if si is not None:
                    self.digits = int(si.digits)
        except Exception as e:
            self.mt5_error = str(e)
            self._mt5_block_until = time.time() + 30
            return
        if tick and tick.time:
            self.server_offset = int(tick.time - time.time())
        self.mt5_ok = True
        self.mt5_error = None

    def _server_to_utc(self, values) -> pd.DatetimeIndex:
        naive = pd.to_datetime(values, unit="s")
        if not isinstance(naive, pd.DatetimeIndex):
            naive = pd.DatetimeIndex(naive)
        try:
            local = naive.tz_localize(SERVER_TZ, ambiguous=True, nonexistent="shift_forward")
        except Exception:
            local = naive.tz_localize("UTC")
        return local.tz_convert("UTC")

    def _rates_df(self, rates) -> pd.DataFrame:
        if rates is None or len(rates) == 0:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        raw = pd.DataFrame(rates)
        idx = self._server_to_utc(raw["time"].to_numpy())
        vol = raw["real_volume"] if "real_volume" in raw else raw["tick_volume"]
        if "real_volume" in raw and "tick_volume" in raw:
            vol = raw["real_volume"].where(raw["real_volume"] > 0, raw["tick_volume"])
        df = pd.DataFrame(
            {
                "open": raw["open"].to_numpy(dtype=float),
                "high": raw["high"].to_numpy(dtype=float),
                "low": raw["low"].to_numpy(dtype=float),
                "close": raw["close"].to_numpy(dtype=float),
                "volume": vol.to_numpy(dtype=float),
            },
            index=idx,
        )
        df.index.name = "time"
        return df[~df.index.duplicated(keep="last")].sort_index()

    def _mt5_rates(self, timeframe, count):
        if not self.mt5_ok or time.time() < self._mt5_block_until:
            return None
        try:
            with _MT5_LOCK:
                rates = mt5.copy_rates_from_pos(self.symbol, timeframe, 0, count)
        except Exception as e:  # pragma: no cover
            self.mt5_error = str(e)
            return None
        return rates if rates is not None else None

    def _fetch_recent(self, full: bool = False):
        if not self.mt5_ok:
            return
        counts = (99999, 60000, 25000, 700) if full else (700,)
        rates = None
        for count in counts:
            rates = self._mt5_rates(mt5.TIMEFRAME_M5, count)
            if rates is not None and len(rates):
                break
        if rates is None or len(rates) == 0:
            return
        new = self._rates_df(rates)
        new = new.dropna(subset=["open", "high", "low", "close"])
        new = new[(new[["open", "high", "low", "close"]] != 0).all(axis=1)]
        if new.empty:
            return
        with self.lock:
            if full or self.recent.empty:
                self.recent = new
            else:
                cut = self.recent.index.max() - pd.Timedelta(days=3)
                base = self.recent[self.recent.index < cut]
                self.recent = pd.concat([base, new]).sort_index()
                self.recent = self.recent[~self.recent.index.duplicated(keep="last")]
            self._last_refresh = time.time()
            self._merged_cache = None
            self._resample_cache = {}
            if full:
                self._backfill_done = True

    def refresh(self, force: bool = False):
        if not self.mt5_ok and time.time() - self._mt5_last_try > 45:
            self._init_mt5()
        if not self.mt5_ok:
            return
        if not self._backfill_done and time.time() - self._backfill_try > 60:
            self._backfill_try = time.time()
            self._fetch_recent(full=True)
        if not force and time.time() - self._last_refresh < 6:
            return
        self._fetch_recent(full=False)

    def _merged(self) -> pd.DataFrame:
        with self.lock:
            if self._merged_cache is not None:
                return self._merged_cache
            if self.recent.empty:
                self._merged_cache = self.hist
                return self._merged_cache
            if self.hist.empty:
                self._merged_cache = self.recent
                return self._merged_cache
            cut = self.recent.index.min()
            h = self.hist[self.hist.index < cut]
            self._merged_cache = pd.concat([h, self.recent]).sort_index()
            self._merged_cache = self._merged_cache[~self._merged_cache.index.duplicated(keep="last")]
            return self._merged_cache

    # --------------------------------------------------------------- velas
    def _resample(self, df: pd.DataFrame, tf: str) -> pd.DataFrame:
        rule = TF_RULES.get(tf)
        if rule is None:
            return df
        if df.empty:
            return df
        out = df.resample(rule, label="left", closed="left", origin="start_day").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        )
        return out.dropna(subset=["open", "high", "low", "close"])

    def _resample_cached(self, df: pd.DataFrame, tf: str) -> pd.DataFrame:
        """Resample con caché corta: en oro el merged tiene ~16 años y
        re-muestrear en cada llamada costaba 60-200 ms por petición."""
        rule = TF_RULES.get(tf)
        if rule is None or df.empty:
            return df
        now = time.time()
        with self.lock:
            hit = self._resample_cache.get(tf)
        if hit and now - hit[0] < 15:
            return hit[1]
        out = self._resample(df, tf)
        with self.lock:
            self._resample_cache[tf] = (now, out)
        return out

    def _get_m1(self) -> pd.DataFrame:
        if not self.mt5_ok:
            return pd.DataFrame()
        if self._m1 is not None and time.time() - self._m1_ts < 20:
            return self._m1
        rates = self._mt5_rates(mt5.TIMEFRAME_M1, 90000)
        if rates is None:
            return pd.DataFrame()
        self._m1 = self._rates_df(rates)
        self._m1_ts = time.time()
        return self._m1

    def get_candles(
        self,
        tf: str = "5m",
        limit: int = 1200,
        before: int | None = None,
        start: int | None = None,
        end: int | None = None,
    ):
        tf = tf if tf in TF_RULES else "5m"
        limit = max(1, min(int(limit or 1200), 60000))
        self.refresh()

        with self.lock:
            recent = self.recent.copy()
        source = "MT5 + HistData"
        if tf == "1m":
            df = self._get_m1()
            source = "MT5 M1"
            if df.empty:
                df = recent
                source = "MT5 M5 (sin M1)"
        else:
            # Para cualquier TF superior a 1m usamos el histórico completo:
            # el límite se pide en velas del TF, no en velas M5 de MT5.
            df = self._merged()
            source = "MT5 + HistData" if len(self.hist) else "MT5"
            df = self._resample_cached(df, tf)

        if df.empty:
            return {"symbol": self.symbol, "tf": tf, "candles": [], "count": 0, "source": source}

        if start is not None:
            df = df[df.index >= pd.Timestamp(int(start), unit="s", tz="UTC")]
        if end is not None:
            df = df[df.index <= pd.Timestamp(int(end), unit="s", tz="UTC")]
        if before is not None:
            df = df[df.index <= pd.Timestamp(int(before), unit="s", tz="UTC")]
        if limit:
            df = df.tail(limit)

        candles = []
        for ts, o, h, l, c, v in zip(
            df.index,
            df["open"].to_numpy(dtype=float),
            df["high"].to_numpy(dtype=float),
            df["low"].to_numpy(dtype=float),
            df["close"].to_numpy(dtype=float),
            df["volume"].to_numpy(dtype=float),
        ):
            oo, hh, ll, cc = _r(o, self.digits), _r(h, self.digits), _r(l, self.digits), _r(c, self.digits)
            if None in (oo, hh, ll, cc):
                continue
            candles.append(
                {
                    "time": int(ts.timestamp()),
                    "open": oo,
                    "high": hh,
                    "low": ll,
                    "close": cc,
                    "volume": int(v) if not math.isnan(v) else 0,
                }
            )
        return {
            "symbol": self.symbol,
            "tf": tf,
            "candles": candles,
            "count": len(candles),
            "source": source,
            "first": candles[0]["time"] if candles else None,
            "last": candles[-1]["time"] if candles else None,
        }

    # --------------------------------------------------------------- quote
    def quote(self):
        self.refresh()
        now = datetime.now(UTC)
        tick = None
        if self.mt5_ok:
            try:
                with _MT5_LOCK:
                    tick = mt5.symbol_info_tick(self.symbol)
            except Exception:
                tick = None

        with self.lock:
            recent = self.recent
        last_bar = recent.iloc[-1] if len(recent) else None
        nd = self.digits
        bid = _r(tick.bid, nd) if tick and tick.bid else (_r(last_bar["close"], nd) if last_bar is not None else None)
        ask = _r(tick.ask, nd) if tick and tick.ask else bid
        mid = _r((bid + ask) / 2, nd) if bid and ask else bid
        if tick and tick.time:
            qtime = int(self._server_to_utc([tick.time])[0].timestamp())
        else:
            qtime = int(recent.index[-1].timestamp()) if len(recent) else int(now.timestamp())

        # día NY y 24 h
        now_ny = now.astimezone(NY)
        day_start = datetime.combine(now_ny.date(), dtime(0, 0), tzinfo=NY).astimezone(UTC)
        prev = recent[recent.index < day_start]
        today = recent[recent.index >= day_start]
        prev_close = float(prev["close"].iloc[-1]) if len(prev) else None
        day_open = float(today["open"].iloc[0]) if len(today) else None
        day_high = float(today["high"].max()) if len(today) else None
        day_low = float(today["low"].min()) if len(today) else None

        ref = recent[recent.index <= now - timedelta(hours=24)]
        ref_close = float(ref["close"].iloc[-1]) if len(ref) else (float(recent["close"].iloc[0]) if len(recent) else None)
        change = (mid - ref_close) if mid and ref_close else None
        change_pct = (change / ref_close * 100) if change is not None and ref_close else None

        spread = _r(ask - bid, nd) if ask and bid else None
        sym = self._symbol_info()
        out = {
            "symbol": self.symbol,
            "name": self._name(),
            "bid": bid,
            "ask": ask,
            "mid": mid,
            "spread": spread,
            "spread_points": _r((spread or 0) / (sym.get("point") or 0.01), 0),
            "time": qtime,
            "server_time": now.isoformat(),
            "ny_time": now_ny.strftime("%H:%M:%S"),
            "day_open": _r(day_open, nd),
            "day_high": _r(day_high, nd),
            "day_low": _r(day_low, nd),
            "prev_close": _r(prev_close, nd),
            "change": _r(change, nd),
            "change_pct": _r(change_pct, 2),
            "live": bool(self.mt5_ok and tick),
            "source": "MT5" if self.mt5_ok else "HistData",
            "stale": int(max(0, now.timestamp() - qtime)) if qtime else None,
        }
        self._last_quote = out
        self._quote_ts = time.time()
        return out

    def live_bar(self, tf: str = "5m") -> dict | None:
        """Vela en formación del TF pedido, para el WebSocket.

        Antes el WS mandaba siempre la última M5: en un chart 15m/1h eso
        insertaba velas de 5 min en una serie de otro TF. Para 1m no hay
        datos suficientes (None y el cliente refresca por HTTP).
        """
        tf = tf if tf in TF_RULES else "5m"
        if tf == "1m":
            return None
        with self.lock:
            recent = self.recent
            if recent.empty:
                return None
            if tf == "5m":
                row = recent.iloc[-1]
                ts = recent.index[-1]
                o, h, l, c, v = row["open"], row["high"], row["low"], row["close"], row["volume"]
            else:
                rule = TF_RULES.get(tf)
                if not rule:
                    return None
                start = recent.index[-1].floor(rule)
                sub = recent[recent.index >= start]
                if sub.empty:
                    return None
                o = float(sub["open"].iloc[0])
                h = float(sub["high"].max())
                l = float(sub["low"].min())
                c = float(sub["close"].iloc[-1])
                v = float(sub["volume"].sum())
                ts = start
        nd = self.digits
        return {
            "time": int(ts.timestamp()),
            "open": _r(o, nd),
            "high": _r(h, nd),
            "low": _r(l, nd),
            "close": _r(c, nd),
            "volume": int(v) if not math.isnan(v) else 0,
        }

    def _symbol_info(self) -> dict:
        defaults = {
            "point": 0.01,
            "digits": 2,
            "spread": 20,
            "trade_contract_size": 100.0,
            "trade_tick_size": 0.01,
            "trade_tick_value": 1.0,
            "volume_min": 0.01,
            "volume_step": 0.01,
            "volume_max": 100.0,
        }
        defaults.update(FALLBACK_INFO.get(self.symbol, {}))
        if not self.mt5_ok:
            return defaults
        try:
            with _MT5_LOCK:
                si = mt5.symbol_info(self.symbol)
            if not si:
                return defaults
            out = {}
            for k in defaults:
                out[k] = getattr(si, k, defaults[k])
            return out
        except Exception:
            return defaults

    def config(self):
        si = self._symbol_info()
        merged = self._merged()
        first = int(merged.index[0].timestamp()) if len(merged) else None
        last = int(merged.index[-1].timestamp()) if len(merged) else None
        return {
            "symbol": self.symbol,
            "display_symbol": self._name(),
            "broker": "MetaTrader 5",
            "digits": int(si["digits"]),
            "point": float(si["point"]),
            "spread_points": int(si["spread"] or 0),
            "contract_size": float(si["trade_contract_size"]),
            "tick_size": float(si["trade_tick_size"]),
            "tick_value": float(si["trade_tick_value"]),
            "volume_min": float(si["volume_min"]),
            "volume_step": float(si["volume_step"]),
            "volume_max": float(si["volume_max"]),
            "timeframes": TF_ORDER,
            "data_first": first,
            "data_last": last,
            "mt5": self.mt5_ok,
            "mt5_error": self.mt5_error,
            "server_offset_min": round((self.server_offset or 0) / 60) if self.server_offset else None,
            "source": ("HistData 2009-2025 + MT5 en vivo" if len(self.hist) else "MT5 en vivo (sin histórico largo)"),
        }

    def analysis_frame(self, tf: str = "5m", limit: int = 1600) -> pd.DataFrame:
        data = self.get_candles(tf=tf, limit=limit)
        candles = data["candles"]
        if not candles:
            return pd.DataFrame()
        idx = pd.to_datetime([c["time"] for c in candles], unit="s", utc=True)
        df = pd.DataFrame(
            {
                "open": [c["open"] for c in candles],
                "high": [c["high"] for c in candles],
                "low": [c["low"] for c in candles],
                "close": [c["close"] for c in candles],
                "volume": [c["volume"] for c in candles],
            },
            index=idx,
        )
        return df.dropna(subset=["open", "high", "low", "close"])

    def shutdown(self):
        # mt5.shutdown() es global al terminal: solo la primera llamada cuenta.
        global _MT5_SHUTDOWN
        if mt5 is None or _MT5_SHUTDOWN:
            return
        _MT5_SHUTDOWN = True
        try:
            with _MT5_LOCK:
                mt5.shutdown()
        except Exception:
            pass
