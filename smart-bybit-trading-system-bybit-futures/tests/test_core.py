from __future__ import annotations

import unittest

import pandas as pd

from app.backtest import BacktestEngine
from app.config import Settings
from app.indicators import add_indicators
from app.models import Signal
from app.risk_manager import RiskManager
from app.strategy import EMARsiAdxStrategy, StrategyParameters


def sample_ohlcv(rows: int = 120) -> pd.DataFrame:
    prices = []
    price = 100.0
    for index in range(rows):
        price += 0.4 if index < rows // 2 else -0.15
        prices.append(price)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2024-01-01", periods=rows, freq="15min", tz="UTC"),
            "open": [price - 0.2 for price in prices],
            "high": [price + 0.8 for price in prices],
            "low": [price - 0.8 for price in prices],
            "close": prices,
            "volume": [1000.0] * rows,
        }
    )


class CoreTests(unittest.TestCase):
    def test_position_size_formula_and_risk_bounds(self) -> None:
        settings = Settings()
        manager = RiskManager(settings)
        self.assertAlmostEqual(manager.calculate_position_size(10_000, 50_000), 0.012)
        with self.assertRaises(ValueError):
            manager.calculate_position_size(10_000, 50_000, risk_per_trade=0.02)

    def test_indicators_are_added(self) -> None:
        df = add_indicators(sample_ohlcv())
        for column in ("ema_9", "ema_21", "rsi_14", "adx_14", "atr_14", "atr_pct"):
            self.assertIn(column, df.columns)
        self.assertGreater(float(df["atr_14"].iloc[-1]), 0)

    def test_flat_market_returns_no_trade(self) -> None:
        flat = pd.DataFrame(
            {
                "open": [100.0] * 80,
                "high": [100.1] * 80,
                "low": [99.9] * 80,
                "close": [100.0] * 80,
                "volume": [1000.0] * 80,
            }
        )
        strategy = EMARsiAdxStrategy(StrategyParameters())
        signal = strategy.generate_signal("BTCUSDT", flat)
        self.assertEqual(signal.signal, Signal.NO_TRADE)
        self.assertIn("flat_market", signal.reason)

    def test_backtest_smoke(self) -> None:
        settings = Settings()
        metrics = BacktestEngine(settings).run(sample_ohlcv(180))
        self.assertIn("win_rate", metrics)
        self.assertIn("profit_factor", metrics)
        self.assertIn("max_drawdown", metrics)


if __name__ == "__main__":
    unittest.main()

