from __future__ import annotations

import argparse
from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import Settings
from app.models import Side, Signal
from app.risk_manager import RiskManager
from app.strategy import EMARsiAdxStrategy, StrategyParameters


@dataclass(slots=True)
class BacktestTrade:
    symbol: str
    side: Side
    quantity: float
    entry_price: float
    exit_price: float
    pnl: float
    fee: float
    opened_at: str
    closed_at: str
    reason: str

    @property
    def net_pnl(self) -> float:
        return self.pnl - self.fee


@dataclass(slots=True)
class SimPosition:
    symbol: str
    side: Side
    quantity: float
    entry_price: float
    stop_loss: float
    risk_amount: float
    opened_at: str
    high_watermark: float
    low_watermark: float
    partial_taken: bool = False

    def unrealized_pnl(self, price: float) -> float:
        if self.side is Side.LONG:
            return (price - self.entry_price) * self.quantity
        return (self.entry_price - price) * self.quantity


class BacktestEngine:
    def __init__(
        self,
        settings: Settings,
        strategy_params: StrategyParameters | None = None,
        symbol: str = "BTCUSDT",
    ) -> None:
        self.settings = settings
        self.symbol = symbol
        self.params = strategy_params or StrategyParameters.from_settings(settings)
        self.strategy = EMARsiAdxStrategy(self.params)
        self.risk_manager = RiskManager(settings)

    def run(self, ohlcv: pd.DataFrame) -> dict[str, Any]:
        df = self.strategy.with_indicators(ohlcv).dropna().reset_index(drop=True)
        balance = self.settings.initial_balance
        peak_equity = balance
        max_drawdown = 0.0
        position: SimPosition | None = None
        trades: list[BacktestTrade] = []
        equity_curve: list[float] = []

        for index in range(max(self.settings.ema_slow, self.settings.adx_period * 2), len(df)):
            history = df.iloc[: index + 1]
            bar = df.iloc[index]
            price = float(bar["close"])

            if position is not None:
                close_result = self._manage_position(position, bar)
                if close_result is not None:
                    for trade in close_result:
                        balance += trade.net_pnl
                        trades.append(trade)
                    if position.quantity <= 0:
                        position = None

            if position is None:
                signal = self.strategy.generate_signal(self.symbol, history)
                if signal.signal in {Signal.LONG, Signal.SHORT}:
                    side = Side.LONG if signal.signal is Signal.LONG else Side.SHORT
                    entry = self._slipped_price(price, side, is_entry=True)
                    atr = float(bar[f"atr_{self.settings.atr_period}"])
                    stop_loss = (
                        entry - atr * self.params.atr_multiplier
                        if side is Side.LONG
                        else entry + atr * self.params.atr_multiplier
                    )
                    quantity = self.risk_manager.calculate_position_size(
                        balance,
                        entry,
                        risk_per_trade=self.settings.risk_per_trade,
                        leverage=self.settings.leverage,
                    )
                    open_fee = entry * quantity * self.settings.fee_rate
                    balance -= open_fee
                    position = SimPosition(
                        symbol=self.symbol,
                        side=side,
                        quantity=quantity,
                        entry_price=entry,
                        stop_loss=stop_loss,
                        risk_amount=abs(entry - stop_loss) * quantity,
                        opened_at=str(bar.get("timestamp", index)),
                        high_watermark=entry,
                        low_watermark=entry,
                    )

            open_pnl = 0.0 if position is None else position.unrealized_pnl(price)
            equity = balance + open_pnl
            peak_equity = max(peak_equity, equity)
            drawdown = 0.0 if peak_equity == 0 else (peak_equity - equity) / peak_equity
            max_drawdown = max(max_drawdown, drawdown)
            equity_curve.append(equity)

        if position is not None and not df.empty:
            final_bar = df.iloc[-1]
            final_price = self._slipped_price(float(final_bar["close"]), position.side, is_entry=False)
            trade = self._close_trade(position, final_price, final_bar, "end_of_data")
            balance += trade.net_pnl
            trades.append(trade)

        return self._metrics(balance, trades, max_drawdown, equity_curve)

    def _manage_position(self, position: SimPosition, bar: pd.Series) -> list[BacktestTrade] | None:
        price = float(bar["close"])
        high = float(bar["high"])
        low = float(bar["low"])
        atr = float(bar[f"atr_{self.settings.atr_period}"])
        trades: list[BacktestTrade] = []

        position.high_watermark = max(position.high_watermark, high)
        position.low_watermark = min(position.low_watermark, low)

        unrealized = position.unrealized_pnl(price)
        if unrealized >= self.settings.break_even_r * position.risk_amount:
            if position.side is Side.LONG:
                position.stop_loss = max(position.stop_loss, position.entry_price)
            else:
                position.stop_loss = min(position.stop_loss, position.entry_price)

        if not position.partial_taken and unrealized >= self.settings.partial_take_r * position.risk_amount:
            close_qty = position.quantity * self.settings.partial_take_fraction
            exit_price = self._slipped_price(price, position.side, is_entry=False)
            partial = self._close_trade(position, exit_price, bar, "partial_take_profit", close_qty)
            trades.append(partial)
            position.quantity -= close_qty
            position.partial_taken = True

        if position.side is Side.LONG:
            position.stop_loss = max(position.stop_loss, position.high_watermark - atr * self.params.atr_multiplier)
            stop_hit = low <= position.stop_loss
        else:
            position.stop_loss = min(position.stop_loss, position.low_watermark + atr * self.params.atr_multiplier)
            stop_hit = high >= position.stop_loss

        if stop_hit:
            exit_price = self._slipped_price(position.stop_loss, position.side, is_entry=False)
            trades.append(self._close_trade(position, exit_price, bar, "stop_loss"))
            position.quantity = 0.0

        return trades or None

    def _close_trade(
        self,
        position: SimPosition,
        exit_price: float,
        bar: pd.Series,
        reason: str,
        quantity: float | None = None,
    ) -> BacktestTrade:
        qty = position.quantity if quantity is None else quantity
        pnl = self._pnl(position.side, position.entry_price, exit_price, qty)
        fee = (position.entry_price * qty + exit_price * qty) * self.settings.fee_rate
        return BacktestTrade(
            symbol=position.symbol,
            side=position.side,
            quantity=qty,
            entry_price=position.entry_price,
            exit_price=exit_price,
            pnl=pnl,
            fee=fee,
            opened_at=position.opened_at,
            closed_at=str(bar.get("timestamp", "")),
            reason=reason,
        )

    def _metrics(
        self,
        final_balance: float,
        trades: list[BacktestTrade],
        max_drawdown: float,
        equity_curve: list[float],
    ) -> dict[str, Any]:
        wins = [trade.net_pnl for trade in trades if trade.net_pnl > 0]
        losses = [trade.net_pnl for trade in trades if trade.net_pnl <= 0]
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        returns = [
            (equity_curve[index] - equity_curve[index - 1]) / equity_curve[index - 1]
            for index in range(1, len(equity_curve))
            if equity_curve[index - 1] != 0
        ]
        return {
            "initial_balance": self.settings.initial_balance,
            "final_balance": final_balance,
            "net_profit": final_balance - self.settings.initial_balance,
            "net_profit_pct": (final_balance / self.settings.initial_balance - 1) if self.settings.initial_balance else 0,
            "trades": len(trades),
            "win_rate": len(wins) / len(trades) if trades else 0.0,
            "profit_factor": gross_profit / gross_loss if gross_loss else float("inf") if gross_profit else 0.0,
            "max_drawdown": max_drawdown,
            "average_return": sum(returns) / len(returns) if returns else 0.0,
            "trades_detail": [asdict(trade) for trade in trades],
        }

    def _slipped_price(self, price: float, side: Side, is_entry: bool) -> float:
        slip = self.settings.slippage_pct
        if side is Side.LONG:
            return price * (1 + slip if is_entry else 1 - slip)
        return price * (1 - slip if is_entry else 1 + slip)

    @staticmethod
    def _pnl(side: Side, entry_price: float, exit_price: float, quantity: float) -> float:
        if side is Side.LONG:
            return (exit_price - entry_price) * quantity
        return (entry_price - exit_price) * quantity


def load_ohlcv_csv(path: Path | str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df


def main() -> None:
    parser = argparse.ArgumentParser(description="Run strategy backtest on OHLCV CSV")
    parser.add_argument("csv", type=Path, help="CSV with timestamp,open,high,low,close,volume")
    parser.add_argument("--symbol", default="BTCUSDT")
    args = parser.parse_args()

    settings = Settings.from_env()
    metrics = BacktestEngine(settings, symbol=args.symbol).run(load_ohlcv_csv(args.csv))
    for key, value in metrics.items():
        if key != "trades_detail":
            print(f"{key}: {value}")


if __name__ == "__main__":
    main()
