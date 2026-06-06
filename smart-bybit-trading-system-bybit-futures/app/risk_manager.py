from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings


@dataclass(slots=True)
class RiskDecision:
    allowed: bool
    reason: str


class RiskManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def validate_trade_risk(self, risk_per_trade: float | None = None) -> None:
        risk = self.settings.risk_per_trade if risk_per_trade is None else risk_per_trade
        if not self.settings.min_risk_per_trade <= risk <= self.settings.max_risk_per_trade:
            raise ValueError("Risk per trade must be between 3% and 8%")

    def calculate_position_size(
        self,
        balance: float,
        price: float,
        risk_per_trade: float | None = None,
        leverage: float | None = None,
    ) -> float:
        self.validate_trade_risk(risk_per_trade)
        risk = self.settings.risk_per_trade if risk_per_trade is None else risk_per_trade
        lev = self.settings.leverage if leverage is None else leverage
        if balance <= 0:
            raise ValueError("Balance must be positive")
        if price <= 0:
            raise ValueError("Price must be positive")
        if lev <= 0:
            raise ValueError("Leverage must be positive")
        return (balance * risk * lev) / price

    def can_open_position(
        self,
        open_positions: int,
        equity: float,
        daily_start_equity: float,
        peak_equity: float,
    ) -> RiskDecision:
        if open_positions >= self.settings.max_open_positions:
            return RiskDecision(False, "max_open_positions_reached")
        if daily_start_equity > 0:
            daily_loss = max(0.0, daily_start_equity - equity) / daily_start_equity
            if daily_loss >= self.settings.daily_loss_limit:
                return RiskDecision(False, f"daily_loss_limit_reached_{daily_loss:.2%}")
        if peak_equity > 0:
            drawdown = max(0.0, peak_equity - equity) / peak_equity
            if drawdown >= self.settings.max_drawdown_limit:
                return RiskDecision(False, f"max_drawdown_limit_reached_{drawdown:.2%}")
        return RiskDecision(True, "risk_ok")

