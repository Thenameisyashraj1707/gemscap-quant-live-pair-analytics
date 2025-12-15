import asyncio
import json
import time
from dataclasses import dataclass
from typing import List, Optional

import websockets

from .config import SETTINGS
from .db import insert_tick, ensure_db
from .backfill import backfill_from_klines  # ✅ correct import


@dataclass
class IngestionState:
    running: bool = False
    symbols: Optional[List[str]] = None
    last_heartbeat: float = 0.0
    last_error: str = ""
    backfilled: bool = False


async def _stream_symbol(symbol: str, state: IngestionState) -> None:
    url = f"{SETTINGS.BINANCE_FUTURES_WS}/{symbol.lower()}@trade"

    while state.running:
        try:
            async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
                # Don't wipe backfill status messages
                while state.running:
                    msg = await ws.recv()
                    j = json.loads(msg)

                    ts_ms = int(j.get("T") or j.get("E") or int(time.time() * 1000))
                    sym = str(j.get("s") or symbol).upper()
                    price = float(j.get("p"))
                    qty = float(j.get("q"))

                    insert_tick(SETTINGS.DB_PATH, ts_ms, sym, price, qty)
                    state.last_heartbeat = time.time()

        except Exception as e:
            state.last_error = f"{symbol.upper()} stream error: {type(e).__name__}: {e}"
            await asyncio.sleep(2.0)


async def run_ingestion(symbols: List[str], state: IngestionState) -> None:
    ensure_db(SETTINGS.DB_PATH)

    state.running = True
    state.symbols = [s.upper() for s in symbols]
    state.last_heartbeat = time.time()

    # ✅ Backfill ONCE before starting live streams
    if not state.backfilled:
        try:
            state.last_error = "⏳ Backfill started (fetching historical 5m klines)…"

            inserted = backfill_from_klines(
                db_path=SETTINGS.DB_PATH,
                symbols=state.symbols,
                lookback_minutes=2000,
                interval="5m",
                insert_tick_fn=insert_tick,
            )

            state.backfilled = True
            state.last_error = f"✅ Backfill done: {inserted}"

        except Exception as e:
            state.backfilled = True  # avoid retry storms
            state.last_error = f"❌ Backfill failed: {type(e).__name__}: {e}"

    tasks = [asyncio.create_task(_stream_symbol(sym, state)) for sym in state.symbols]

    try:
        await asyncio.gather(*tasks)
    finally:
        state.running = False
        for t in tasks:
            t.cancel()
