from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterable

from app.config import Settings


class SecretRedactionFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._secrets = tuple(secret for secret in secrets if secret)

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        message = str(record.msg)
        for secret in self._secrets:
            message = message.replace(secret, "***")
        record.msg = message
        if record.args:
            redacted_args = []
            for arg in record.args:
                if isinstance(arg, str):
                    value = arg
                    for secret in self._secrets:
                        value = value.replace(secret, "***")
                    redacted_args.append(value)
                else:
                    redacted_args.append(arg)
            record.args = tuple(redacted_args)
        return True


def configure_logging(settings: Settings) -> None:
    log_path = Path(settings.log_dir) / "bot.log"
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    file_handler = RotatingFileHandler(log_path, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(formatter)

    redaction = SecretRedactionFilter((settings.bybit_api_key, settings.bybit_api_secret, settings.telegram_bot_token))
    stream_handler.addFilter(redaction)
    file_handler.addFilter(redaction)

    root.addHandler(stream_handler)
    root.addHandler(file_handler)
