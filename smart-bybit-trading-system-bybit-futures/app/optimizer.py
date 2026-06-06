from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from itertools import product
from pathlib import Path
from typing import Any

import pandas as pd

from app.backtest import BacktestEngine, load_ohlcv_csv
from app.config import Settings
from app.strategy import StrategyParameters


@dataclass(slots=True)
class OptimizationResult:
    score: float
    params: StrategyParameters
    metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "params": asdict(self.params),
            "metrics": {key: value for key, value in self.metrics.items() if key != "trades_detail"},
        }


class ParameterOptimizer:
    def __init__(self, settings: Settings, symbol: str = "BTCUSDT") -> None:
        self.settings = settings
        self.symbol = symbol

    def optimize(self, ohlcv: pd.DataFrame, top_n: int = 10) -> list[OptimizationResult]:
        results: list[OptimizationResult] = []
        for atr_multiplier, rsi_long, rsi_short, adx_filter in product(
            self._float_range(1.5, 3.0, 0.5),
            range(25, 41, 5),
            range(60, 76, 5),
            range(18, 31, 3),
        ):
            params = StrategyParameters.from_settings(self.settings)
            params.atr_multiplier = float(atr_multiplier)
            params.rsi_long = float(rsi_long)
            params.rsi_short = float(rsi_short)
            params.adx_filter = float(adx_filter)
            params.flat_adx = min(params.flat_adx, params.adx_filter)

            metrics = BacktestEngine(self.settings, params, symbol=self.symbol).run(ohlcv)
            score = self._score(metrics)
            results.append(OptimizationResult(score, params, metrics))

        results.sort(key=lambda result: result.score, reverse=True)
        return results[:top_n]

    @staticmethod
    def _score(metrics: dict[str, Any]) -> float:
        profit = float(metrics["net_profit_pct"])
        drawdown = float(metrics["max_drawdown"])
        trade_penalty = 0.05 if int(metrics["trades"]) < 5 else 0.0
        return profit - drawdown - trade_penalty

    @staticmethod
    def _float_range(start: float, stop: float, step: float) -> list[float]:
        values: list[float] = []
        current = start
        while current <= stop + 1e-9:
            values.append(round(current, 6))
            current += step
        return values


def main() -> None:
    parser = argparse.ArgumentParser(description="Optimize strategy parameters on OHLCV CSV")
    parser.add_argument("csv", type=Path, help="CSV with timestamp,open,high,low,close,volume")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args()

    settings = Settings.from_env()
    ohlcv = load_ohlcv_csv(args.csv)
    results = ParameterOptimizer(settings, symbol=args.symbol).optimize(ohlcv, top_n=args.top)
    for index, result in enumerate(results, start=1):
        print(f"#{index}: {result.to_dict()}")


if __name__ == "__main__":
    main()

