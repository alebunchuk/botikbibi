from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class Signal(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    NO_TRADE = "NO_TRADE"


class Side(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"

    @property
    def close_order_side(self) -> str:
        return "Sell" if self is Side.LONG else "Buy"

    @property
    def open_order_side(self) -> str:
        return "Buy" if self is Side.LONG else "Sell"


@dataclass(slots=True)
class TradingSignal:
    symbol: str
    signal: Signal
    reason: str
    price: float
    timestamp: str = field(default_factory=utc_now_iso)
    indicators: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class Position:
    symbol: str
    side: Side
    quantity: float
    entry_price: float
    stop_loss: float
    initial_stop_loss: float
    risk_amount: float
    leverage: float
    opened_at: str = field(default_factory=utc_now_iso)
    high_watermark: float = 0.0
    low_watermark: float = 0.0
    partial_taken: bool = False
    status: str = "OPEN"

    def __post_init__(self) -> None:
        if self.high_watermark <= 0:
            self.high_watermark = self.entry_price
        if self.low_watermark <= 0:
            self.low_watermark = self.entry_price

    def unrealized_pnl(self, mark_price: float) -> float:
        if self.side is Side.LONG:
            return (mark_price - self.entry_price) * self.quantity
        return (self.entry_price - mark_price) * self.quantity

    def notional(self, price: float | None = None) -> float:
        return self.quantity * (price if price is not None else self.entry_price)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["side"] = self.side.value
        data["partial_taken"] = int(self.partial_taken)
        return data

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Position":
        return cls(
            symbol=row["symbol"],
            side=Side(row["side"]),
            quantity=float(row["quantity"]),
            entry_price=float(row["entry_price"]),
            stop_loss=float(row["stop_loss"]),
            initial_stop_loss=float(row["initial_stop_loss"]),
            risk_amount=float(row["risk_amount"]),
            leverage=float(row["leverage"]),
            opened_at=row["opened_at"],
            high_watermark=float(row["high_watermark"]),
            low_watermark=float(row["low_watermark"]),
            partial_taken=bool(row["partial_taken"]),
            status=row["status"],
        )

