from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.config import RISK_WARNING, Settings
from app.exchange import BybitExchange
from app.position_manager import PositionManager
from app.risk_manager import RiskManager
from app.storage import TradeStore
from app.strategy import EMARsiAdxStrategy, StrategyParameters

logger = logging.getLogger(__name__)
Notifier = Callable[[str], None]


class TradingEngine:
    def __init__(self, settings: Settings, notifier: Notifier | None = None) -> None:
        self.settings = settings
        self.store = TradeStore(settings.db_path)
        self.exchange = BybitExchange(settings)
        self.risk_manager = RiskManager(settings)
        self.strategy = EMARsiAdxStrategy(StrategyParameters.from_settings(settings))
        self.notifier = notifier or (lambda message: None)
        self.position_manager = PositionManager(
            settings,
            self.exchange,
            self.store,
            self.risk_manager,
            self.notifier,
        )
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False
        self._last_error: str | None = None
        self._ensure_daily_state()

    def start(self) -> None:
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="trading-engine", daemon=True)
        self._thread.start()
        logger.info("Trading engine started. %s", RISK_WARNING)

    def stop(self) -> None:
        self._stop_event.set()
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=10)
        logger.info("Trading engine stopped")

    def tick(self) -> None:
        self._ensure_daily_state()
        position = self.store.get_open_position()

        if position is not None:
            ohlcv = self.exchange.get_ohlcv(position.symbol)
            df = self.strategy.with_indicators(ohlcv)
            self.position_manager.update_position(position, df)
            self._update_peak_equity()
            return

        if not self.settings.paper_trading:
            live_positions = self.exchange.get_open_positions()
            if live_positions:
                message = "Live open position detected without local state; opening new orders is paused"
                logger.warning("%s: %s", message, live_positions)
                self.notifier(message)
                return

        equity = self.equity()
        decision = self.risk_manager.can_open_position(
            self.store.count_open_positions(),
            equity,
            self.daily_start_equity(),
            self.peak_equity(),
        )
        if not decision.allowed:
            logger.warning("Trading paused by risk manager: %s", decision.reason)
            if "daily_loss_limit" in decision.reason:
                self.notifier(f"Daily loss limit reached: {decision.reason}")
            return

        for symbol in self.settings.symbols:
            ohlcv = self.exchange.get_ohlcv(symbol)
            df = self.strategy.with_indicators(ohlcv)
            signal = self.strategy.generate_signal(symbol, ohlcv)
            logger.info("%s signal: %s (%s)", symbol, signal.signal.value, signal.reason)
            if signal.signal.value in {"LONG", "SHORT"}:
                self.position_manager.open_from_signal(signal, equity, df.iloc[-1])
                break
        self._update_peak_equity()

    def force_close(self) -> bool:
        return self.position_manager.force_close()

    def set_risk(self, risk: float) -> None:
        self.risk_manager.validate_trade_risk(risk)
        self.settings.risk_per_trade = risk

    def set_leverage(self, leverage: float) -> None:
        if leverage <= 0:
            raise ValueError("Leverage must be positive")
        self.settings.leverage = leverage

    def balance(self) -> float:
        if self.settings.paper_trading:
            return self.settings.initial_balance + self.store.realized_pnl()
        return self.exchange.get_balance()

    def equity(self) -> float:
        balance = self.balance()
        position = self.store.get_open_position()
        if position is None:
            return balance
        try:
            mark = float(self.exchange.get_ohlcv(position.symbol, limit=2).iloc[-1]["close"])
            return balance + position.unrealized_pnl(mark)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not calculate open-position equity: %s", exc)
            return balance

    def status(self) -> dict[str, Any]:
        position = self.store.get_open_position()
        return {
            "running": self._running,
            "paper_trading": self.settings.paper_trading,
            "testnet": self.settings.bybit_testnet,
            "symbols": self.settings.symbols,
            "risk_per_trade": self.settings.risk_per_trade,
            "leverage": self.settings.leverage,
            "balance": round(self.balance(), 4),
            "equity": round(self.equity(), 4),
            "daily_start_equity": round(self.daily_start_equity(), 4),
            "peak_equity": round(self.peak_equity(), 4),
            "open_position": None if position is None else position.to_dict(),
            "last_error": self._last_error,
        }

    def daily_start_equity(self) -> float:
        return float(self.store.get_state("daily_start_equity", str(self.balance())) or self.balance())

    def peak_equity(self) -> float:
        return float(self.store.get_state("peak_equity", str(self.balance())) or self.balance())

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
                self._last_error = None
            except Exception as exc:  # noqa: BLE001
                self._last_error = str(exc)
                logger.exception("Trading loop error")
                self.notifier(f"System error: {exc}")
            self._stop_event.wait(self.settings.poll_seconds)
        self._running = False

    def _ensure_daily_state(self) -> None:
        today = datetime.now(UTC).date().isoformat()
        stored_day = self.store.get_state("daily_date")
        if stored_day != today:
            self.store.set_state("daily_date", today)
            self.store.set_state("daily_start_equity", self.balance())
        if self.store.get_state("peak_equity") is None:
            self.store.set_state("peak_equity", self.balance())

    def _update_peak_equity(self) -> None:
        equity = self.equity()
        if equity > self.peak_equity():
            self.store.set_state("peak_equity", equity)
