from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator

from app.models import Position


class TradeStore:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS positions (
                    symbol TEXT PRIMARY KEY,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    initial_stop_loss REAL NOT NULL,
                    risk_amount REAL NOT NULL,
                    leverage REAL NOT NULL,
                    opened_at TEXT NOT NULL,
                    high_watermark REAL NOT NULL,
                    low_watermark REAL NOT NULL,
                    partial_taken INTEGER NOT NULL,
                    status TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    pnl REAL NOT NULL,
                    fee REAL NOT NULL,
                    opened_at TEXT NOT NULL,
                    closed_at TEXT NOT NULL,
                    reason TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    def save_position(self, position: Position) -> None:
        data = position.to_dict()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO positions (
                    symbol, side, quantity, entry_price, stop_loss, initial_stop_loss,
                    risk_amount, leverage, opened_at, high_watermark, low_watermark,
                    partial_taken, status
                )
                VALUES (
                    :symbol, :side, :quantity, :entry_price, :stop_loss, :initial_stop_loss,
                    :risk_amount, :leverage, :opened_at, :high_watermark, :low_watermark,
                    :partial_taken, :status
                )
                ON CONFLICT(symbol) DO UPDATE SET
                    side = excluded.side,
                    quantity = excluded.quantity,
                    entry_price = excluded.entry_price,
                    stop_loss = excluded.stop_loss,
                    initial_stop_loss = excluded.initial_stop_loss,
                    risk_amount = excluded.risk_amount,
                    leverage = excluded.leverage,
                    opened_at = excluded.opened_at,
                    high_watermark = excluded.high_watermark,
                    low_watermark = excluded.low_watermark,
                    partial_taken = excluded.partial_taken,
                    status = excluded.status
                """,
                data,
            )

    def get_open_position(self) -> Position | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM positions WHERE status = 'OPEN' LIMIT 1").fetchone()
        return None if row is None else Position.from_row(dict(row))

    def count_open_positions(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM positions WHERE status = 'OPEN'").fetchone()
        return int(row["count"])

    def clear_position(self, symbol: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM positions WHERE symbol = ?", (symbol,))

    def record_trade(
        self,
        symbol: str,
        side: str,
        quantity: float,
        entry_price: float,
        exit_price: float,
        pnl: float,
        fee: float,
        opened_at: str,
        reason: str,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO trades (
                    symbol, side, quantity, entry_price, exit_price,
                    pnl, fee, opened_at, closed_at, reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    symbol,
                    side,
                    quantity,
                    entry_price,
                    exit_price,
                    pnl,
                    fee,
                    opened_at,
                    datetime.now(UTC).isoformat(),
                    reason,
                ),
            )

    def realized_pnl(self) -> float:
        with self.connect() as conn:
            row = conn.execute("SELECT COALESCE(SUM(pnl - fee), 0) AS pnl FROM trades").fetchone()
        return float(row["pnl"])

    def daily_realized_pnl(self) -> float:
        today = datetime.now(UTC).date().isoformat()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(pnl - fee), 0) AS pnl FROM trades WHERE substr(closed_at, 1, 10) = ?",
                (today,),
            ).fetchone()
        return float(row["pnl"])

    def get_state(self, key: str, default: str | None = None) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return default if row is None else str(row["value"])

    def set_state(self, key: str, value: Any) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

