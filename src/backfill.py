# src/backfill.py
import time
import requests
from typing import List, Dict, Tuple

BINANCE_FUTURES_REST = "https://fapi.binance.com"

def fetch_futures_klines(symbol: str, interval: str, start_ms: int, end_ms: int, limit: int = 1500):
    url = f"{BINANCE_FUTURES_REST}/fapi/v1/klines"
    params = {
        "symbol": symbol.upper(),
        "interval": interval,
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": limit,
    }
    r = requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    return r.json()

def backfill_from_klines(
    db_path,
    symbols: List[str],
    lookback_minutes: int = 2000,
    interval: str = "5m",
    insert_tick_fn=None,
) -> Dict[str, int]:
    """
    Backfill: inserts one pseudo-tick per candle using closeTime and close price.
    Returns counts inserted per symbol. Raises error if API fails.
    """
    if insert_tick_fn is None:
        raise ValueError("insert_tick_fn must be provided")

    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(lookback_minutes * 60 * 1000)

    inserted = {}

    for sym in symbols:
        klines = fetch_futures_klines(sym, interval, start_ms, end_ms, limit=1500)

        count = 0
        for k in klines:
            close_time = int(k[6])      # closeTime (ms)
            close_price = float(k[4])   # close
            qty = float(k[5])           # volume (proxy)
            insert_tick_fn(db_path, close_time, sym.upper(), close_price, qty)
            count += 1

        inserted[sym] = count
        time.sleep(0.1)

    return inserted
    