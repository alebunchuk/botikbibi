from __future__ import annotations

import logging
import time

from app.config import RISK_WARNING, Settings
from app.logger import configure_logging
from app.telegram_bot import TelegramControlPanel, TelegramNotifier
from app.trading_engine import TradingEngine

logger = logging.getLogger(__name__)


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings)
    logger.warning(RISK_WARNING)
    if settings.paper_trading:
        logger.info("Paper trading mode is ON. No live orders will be sent.")
    elif settings.bybit_testnet:
        logger.info("Live order execution is enabled on Bybit testnet.")
    else:
        logger.warning("LIVE MAINNET ORDER EXECUTION IS ENABLED.")

    notifier = TelegramNotifier(settings)
    engine = TradingEngine(settings, notifier=notifier.send)
    if settings.auto_start:
        engine.start()

    try:
        if settings.telegram_bot_token:
            TelegramControlPanel(settings, engine).run()
        else:
            logger.info("Telegram panel disabled. Set TELEGRAM_BOT_TOKEN to enable commands.")
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        logger.info("Shutdown requested")
    finally:
        engine.stop()


if __name__ == "__main__":
    main()

