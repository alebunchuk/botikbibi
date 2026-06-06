from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.config import Settings
from app.indicators import add_indicators
from app.models import Signal, TradingSignal


@dataclass(slots=True)
class StrategyParameters:
    ema_fast: int = 9
    ema_slow: int = 21
    rsi_period: int = 14
    adx_period: int = 14
    atr_period: int = 14
    rsi_long: float = 35.0
    rsi_short: float = 65.0
    adx_filter: float = 25.0
    flat_adx: float = 20.0
    atr_min_pct: float = 0.001
    atr_multiplier: float = 2.0

    @classmethod
    def from_settings(cls, settings: Settings) -> "StrategyParameters":
        return cls(
            ema_fast=settings.ema_fast,
            ema_slow=settings.ema_slow,
            rsi_period=settings.rsi_period,
            adx_period=settings.adx_period,
            atr_period=settings.atr_period,
            rsi_long=settings.rsi_long,
            rsi_short=settings.rsi_short,
            adx_filter=settings.adx_filter,
            flat_adx=settings.flat_adx,
            atr_min_pct=settings.atr_min_pct,
            atr_multiplier=settings.atr_multiplier,
        )


class EMARsiAdxStrategy:
    def __init__(self, params: StrategyParameters) -> None:
        self.params = params

    def with_indicators(self, ohlcv: pd.DataFrame) -> pd.DataFrame:
        return add_indicators(
            ohlcv,
            ema_fast=self.params.ema_fast,
            ema_slow=self.params.ema_slow,
            rsi_period=self.params.rsi_period,
            adx_period=self.params.adx_period,
            atr_period=self.params.atr_period,
        )

    def generate_signal(self, symbol: str, ohlcv: pd.DataFrame) -> TradingSignal:
        df = self.with_indicators(ohlcv)
        last = df.iloc[-1]

        ema_fast_col = f"ema_{self.params.ema_fast}"
        ema_slow_col = f"ema_{self.params.ema_slow}"
        rsi_col = f"rsi_{self.params.rsi_period}"
        adx_col = f"adx_{self.params.adx_period}"
        atr_col = f"atr_{self.params.atr_period}"

        price = float(last["close"])
        indicators = {
            "ema_fast": float(last[ema_fast_col]),
            "ema_slow": float(last[ema_slow_col]),
            "rsi": float(last[rsi_col]),
            "adx": float(last[adx_col]),
            "atr": float(last[atr_col]) if pd.notna(last[atr_col]) else 0.0,
            "atr_pct": float(last["atr_pct"]) if pd.notna(last["atr_pct"]) else 0.0,
        }

        if any(pd.isna(value) for value in indicators.values()):
            return TradingSignal(symbol, Signal.NO_TRADE, "not_enough_indicator_data", price, indicators=indicators)

        if indicators["adx"] < self.params.flat_adx:
            return TradingSignal(
                symbol,
                Signal.NO_TRADE,
                f"flat_market_adx_{indicators['adx']:.2f}_lt_{self.params.flat_adx}",
                price,
                indicators=indicators,
            )

        if indicators["atr_pct"] < self.params.atr_min_pct:
            return TradingSignal(
                symbol,
                Signal.NO_TRADE,
                f"low_volatility_atr_pct_{indicators['atr_pct']:.5f}_lt_{self.params.atr_min_pct}",
                price,
                indicators=indicators,
            )

        long_condition = (
            indicators["ema_fast"] > indicators["ema_slow"]
            and indicators["rsi"] < self.params.rsi_long
            and indicators["adx"] > self.params.adx_filter
        )
        if long_condition:
            return TradingSignal(symbol, Signal.LONG, "ema_rsi_adx_long", price, indicators=indicators)

        short_condition = (
            indicators["ema_fast"] < indicators["ema_slow"]
            and indicators["rsi"] > self.params.rsi_short
            and indicators["adx"] > self.params.adx_filter
        )
        if short_condition:
            return TradingSignal(symbol, Signal.SHORT, "ema_rsi_adx_short", price, indicators=indicators)

        return TradingSignal(symbol, Signal.NO_TRADE, "strategy_conditions_not_met", price, indicators=indicators)

