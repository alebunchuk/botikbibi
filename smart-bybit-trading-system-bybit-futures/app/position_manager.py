from __future__ import annotations

import logging
from collections.abc import Callable

import pandas as pd

from app.config import Settings
from app.exchange import BybitExchange
from app.models import Position, Side, Signal, TradingSignal
from app.risk_manager import RiskManager
from app.storage import TradeStore

logger = logging.getLogger(__name__)
Notifier = Callable[[str], None]


class PositionManager:
    def __init__(
        self,
        settings: Settings,
        exchange: BybitExchange,
        store: TradeStore,
        risk_manager: RiskManager,
        notifier: Notifier | None = None,
    ) -> None:
        self.settings = settings
        self.exchange = exchange
        self.store = store
        self.risk_manager = risk_manager
        self.notifier = notifier or (lambda message: None)

    def open_from_signal(self, signal: TradingSignal, balance: float, latest_bar: pd.Series) -> Position | None:
        if signal.signal not in {Signal.LONG, Signal.SHORT}:
            return None

        side = Side.LONG if signal.signal is Signal.LONG else Side.SHORT
        entry_price = float(latest_bar["close"])
        atr = float(latest_bar[f"atr_{self.settings.atr_period}"])
        quantity = self.risk_manager.calculate_position_size(balance, entry_price)
        if quantity <= 0:
            raise ValueError("Calculated position quantity is zero")

        if side is Side.LONG:
            stop_loss = entry_price - atr * self.settings.atr_multiplier
        else:
            stop_loss = entry_price + atr * self.settings.atr_multiplier

        risk_amount = abs(entry_price - stop_loss) * quantity
        self.exchange.set_leverage(signal.symbol, self.settings.leverage)
        self.exchange.place_market_order(
            signal.symbol,
            side,
            quantity,
            reduce_only=False,
            reference_price=entry_price,
        )

        position = Position(
            symbol=signal.symbol,
            side=side,
            quantity=quantity,
            entry_price=entry_price,
            stop_loss=stop_loss,
            initial_stop_loss=stop_loss,
            risk_amount=risk_amount,
            leverage=self.settings.leverage,
            high_watermark=entry_price,
            low_watermark=entry_price,
        )
        self.store.save_position(position)
        message = (
            f"Opened {side.value} {signal.symbol}: qty={quantity:.6f}, "
            f"entry={entry_price:.2f}, SL={stop_loss:.2f}"
        )
        logger.info(message)
        self.notifier(message)
        return position

    def update_position(self, position: Position, ohlcv_with_indicators: pd.DataFrame) -> Position | None:
        last = ohlcv_with_indicators.iloc[-1]
        price = float(last["close"])
        high = float(last["high"])
        low = float(last["low"])
        atr = float(last[f"atr_{self.settings.atr_period}"])

        position.high_watermark = max(position.high_watermark, high)
        position.low_watermark = min(position.low_watermark, low)

        unrealized = position.unrealized_pnl(price)
        if position.risk_amount > 0 and unrealized >= self.settings.break_even_r * position.risk_amount:
            self._move_to_break_even(position)

        if position.risk_amount > 0 and not position.partial_taken:
            if unrealized >= self.settings.partial_take_r * position.risk_amount:
                self._take_partial(position, price)

        self._apply_trailing_stop(position, atr)
        stop_hit = (position.side is Side.LONG and low <= position.stop_loss) or (
            position.side is Side.SHORT and high >= position.stop_loss
        )
        if stop_hit:
            self._close_position(position, position.stop_loss, "stop_loss")
            return None

        self.store.save_position(position)
        return position

    def force_close(self, reason: str = "force_close") -> bool:
        position = self.store.get_open_position()
        if position is None:
            return False
        try:
            exit_price = float(self.exchange.get_ohlcv(position.symbol, limit=2).iloc[-1]["close"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not fetch latest price for force close, using entry price fallback: %s", exc)
            exit_price = position.entry_price
        self._close_position(position, exit_price, reason)
        return True

    def _move_to_break_even(self, position: Position) -> None:
        if position.side is Side.LONG and position.stop_loss < position.entry_price:
            position.stop_loss = position.entry_price
            self.notifier(f"Break-even activated for {position.symbol}: SL moved to entry")
        elif position.side is Side.SHORT and position.stop_loss > position.entry_price:
            position.stop_loss = position.entry_price
            self.notifier(f"Break-even activated for {position.symbol}: SL moved to entry")

    def _take_partial(self, position: Position, price: float) -> None:
        close_qty = position.quantity * self.settings.partial_take_fraction
        if close_qty <= 0:
            return
        self.exchange.place_market_order(
            position.symbol,
            position.side,
            close_qty,
            reduce_only=True,
            reference_price=price,
        )
        pnl = self._pnl(position.side, position.entry_price, price, close_qty)
        fee = self._fee(position.entry_price, price, close_qty)
        self.store.record_trade(
            position.symbol,
            position.side.value,
            close_qty,
            position.entry_price,
            price,
            pnl,
            fee,
            position.opened_at,
            "partial_take_profit",
        )
        position.quantity -= close_qty
        position.partial_taken = True
        message = f"Partial take-profit {position.symbol}: closed {close_qty:.6f}, pnl={pnl - fee:.2f}"
        logger.info(message)
        self.notifier(message)

    def _apply_trailing_stop(self, position: Position, atr: float) -> None:
        if position.side is Side.LONG:
            trailing = position.high_watermark - atr * self.settings.atr_multiplier
            position.stop_loss = max(position.stop_loss, trailing)
        else:
            trailing = position.low_watermark + atr * self.settings.atr_multiplier
            position.stop_loss = min(position.stop_loss, trailing)

    def _close_position(self, position: Position, exit_price: float, reason: str) -> None:
        self.exchange.place_market_order(
            position.symbol,
            position.side,
            position.quantity,
            reduce_only=True,
            reference_price=exit_price,
        )
        pnl = self._pnl(position.side, position.entry_price, exit_price, position.quantity)
        fee = self._fee(position.entry_price, exit_price, position.quantity)
        self.store.record_trade(
            position.symbol,
            position.side.value,
            position.quantity,
            position.entry_price,
            exit_price,
            pnl,
            fee,
            position.opened_at,
            reason,
        )
        self.store.clear_position(position.symbol)
        message = f"Closed {position.side.value} {position.symbol}: exit={exit_price:.2f}, pnl={pnl - fee:.2f}, reason={reason}"
        logger.info(message)
        self.notifier(message)

    @staticmethod
    def _pnl(side: Side, entry_price: float, exit_price: float, quantity: float) -> float:
        if side is Side.LONG:
            return (exit_price - entry_price) * quantity
        return (entry_price - exit_price) * quantity

    def _fee(self, entry_price: float, exit_price: float, quantity: float) -> float:
        return (entry_price * quantity + exit_price * quantity) * self.settings.fee_rate
