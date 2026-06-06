from __future__ import annotations

import logging
from typing import Any

from app.config import RISK_WARNING, Settings
from app.trading_engine import TradingEngine

logger = logging.getLogger(__name__)


class TelegramNotifier:
    def __init__(self, settings: Settings) -> None:
        self.token = settings.telegram_bot_token
        self.chat_id = settings.telegram_chat_id

    def send(self, message: str) -> None:
        if not self.token or not self.chat_id:
            return
        try:
            import requests

            requests.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                json={"chat_id": self.chat_id, "text": message},
                timeout=10,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Telegram notification failed: %s", exc)


class TelegramControlPanel:
    def __init__(self, settings: Settings, engine: TradingEngine) -> None:
        self.settings = settings
        self.engine = engine

    def run(self) -> None:
        if not self.settings.telegram_bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is required to start Telegram panel")
        try:
            from telegram import Update
            from telegram.ext import Application, CommandHandler, ContextTypes
        except ImportError as exc:
            raise RuntimeError("python-telegram-bot is required for Telegram panel") from exc

        async def start_bot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            self.engine.start()
            await update.message.reply_text(f"Bot started.\n{RISK_WARNING}")

        async def stop_bot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            self.engine.stop()
            await update.message.reply_text("Bot stopped.")

        async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await update.message.reply_text(self._format_status(self.engine.status()))

        async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await update.message.reply_text(f"Balance: {self.engine.balance():.4f} USDT")

        async def set_risk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            try:
                value = float(context.args[0])
                if value > 1:
                    value /= 100
                self.engine.set_risk(value)
                await update.message.reply_text(f"Risk per trade set to {value:.2%}")
            except Exception as exc:  # noqa: BLE001
                await update.message.reply_text(f"Usage: /set_risk X, where X is 0.03-0.08 or 3-8. Error: {exc}")

        async def set_leverage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            try:
                value = float(context.args[0])
                self.engine.set_leverage(value)
                await update.message.reply_text(f"Leverage set to {value:g}x")
            except Exception as exc:  # noqa: BLE001
                await update.message.reply_text(f"Usage: /set_leverage X. Error: {exc}")

        async def force_close(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            closed = self.engine.force_close()
            await update.message.reply_text("Position closed." if closed else "No open position.")

        application = Application.builder().token(self.settings.telegram_bot_token).build()
        application.add_handler(CommandHandler("start_bot", start_bot))
        application.add_handler(CommandHandler("stop_bot", stop_bot))
        application.add_handler(CommandHandler("status", status))
        application.add_handler(CommandHandler("balance", balance))
        application.add_handler(CommandHandler("set_risk", set_risk))
        application.add_handler(CommandHandler("set_leverage", set_leverage))
        application.add_handler(CommandHandler("force_close", force_close))
        application.run_polling()

    @staticmethod
    def _format_status(status: dict[str, Any]) -> str:
        position = status["open_position"]
        if position:
            position_text = (
                f"{position['side']} {position['symbol']} qty={float(position['quantity']):.6f} "
                f"entry={float(position['entry_price']):.2f} SL={float(position['stop_loss']):.2f}"
            )
        else:
            position_text = "none"
        return (
            f"running: {status['running']}\n"
            f"paper: {status['paper_trading']} testnet: {status['testnet']}\n"
            f"symbols: {', '.join(status['symbols'])}\n"
            f"risk: {status['risk_per_trade']:.2%} leverage: {status['leverage']:g}x\n"
            f"balance: {status['balance']:.4f} equity: {status['equity']:.4f}\n"
            f"position: {position_text}\n"
            f"last_error: {status['last_error'] or 'none'}"
        )
