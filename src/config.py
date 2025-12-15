from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Settings:
    DB_PATH: Path = Path("data") / "ticks.db"
    BINANCE_FUTURES_WS: str = "wss://fstream.binance.com/ws"
    MAX_TICKS_IN_MEMORY: int = 200_000  # UI safety

SETTINGS = Settings()
