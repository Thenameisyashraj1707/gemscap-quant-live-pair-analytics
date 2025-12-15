import sqlite3
from pathlib import Path
from typing import Optional
import pandas as pd

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ticks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_ms INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  price REAL NOT NULL,
  qty REAL NOT NULL,
  UNIQUE(symbol, ts_ms)
);

CREATE INDEX IF NOT EXISTS idx_ticks_symbol_ts ON ticks(symbol, ts_ms);
"""


def ensure_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.executescript(SCHEMA_SQL)
        con.commit()


def insert_tick(db_path: Path, ts_ms: int, symbol: str, price: float, qty: float) -> None:
    with sqlite3.connect(db_path) as con:
        con.execute(
            "INSERT OR IGNORE INTO ticks (ts_ms, symbol, price, qty) VALUES (?, ?, ?, ?)",
            (int(ts_ms), symbol.upper(), float(price), float(qty)),
        )
        con.commit()


def read_ticks(
    db_path: Path,
    symbol: str,
    lookback_minutes: int = 120,
    limit: Optional[int] = None,
) -> pd.DataFrame:
    """
    Read last N minutes of ticks, but relative to the latest tick stored in DB
    (NOT system time). This prevents issues when OS time is wrong.
    """
    q_limit = f"LIMIT {int(limit)}" if limit else ""

    sql = f"""
    SELECT ts_ms, symbol, price, qty
    FROM ticks
    WHERE symbol = ?
      AND ts_ms >= (
        COALESCE(
          (SELECT MAX(ts_ms) FROM ticks WHERE symbol = ?),
          0
        ) - (? * 60 * 1000)
      )
    ORDER BY ts_ms ASC
    {q_limit}
    """

    with sqlite3.connect(db_path) as con:
        df = pd.read_sql_query(
            sql,
            con,
            params=(symbol.upper(), symbol.upper(), int(lookback_minutes)),
        )

    if df.empty:
        return df

    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True).dt.tz_convert(None)
    df = df.drop(columns=["ts_ms"])
    df = df.set_index("ts").sort_index()
    return df
