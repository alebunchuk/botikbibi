from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


RISK_WARNING = "Фьючерсная торговля связана с высоким риском. Возможна потеря капитала."


def _load_env_file(path: str = ".env") -> None:
    env_path = Path(path)
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return default if raw is None or raw == "" else float(raw)


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return default if raw is None or raw == "" else int(raw)


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return tuple(item.strip().upper() for item in raw.split(",") if item.strip())


@dataclass(slots=True)
class Settings:
    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    bybit_testnet: bool = True
    paper_trading: bool = True
    category: str = "linear"
    account_type: str = "UNIFIED"

    symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")
    interval: str = "15"
    ohlcv_limit: int = 250
    poll_seconds: int = 60
    auto_start: bool = False

    initial_balance: float = 10_000.0
    risk_per_trade: float = 0.03
    min_risk_per_trade: float = 0.03
    max_risk_per_trade: float = 0.08
    leverage: float = 2.0
    max_open_positions: int = 1
    daily_loss_limit: float = 0.20
    max_drawdown_limit: float = 0.40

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

    break_even_r: float = 2.0
    partial_take_r: float = 4.0
    partial_take_fraction: float = 0.40
    fee_rate: float = 0.0006
    slippage_pct: float = 0.0005

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    db_path: Path = Path("data/trades.db")
    log_dir: Path = Path("data/logs")

    @classmethod
    def from_env(cls) -> "Settings":
        _load_env_file()
        settings = cls(
            bybit_api_key=os.getenv("BYBIT_API_KEY", ""),
            bybit_api_secret=os.getenv("BYBIT_API_SECRET", ""),
            bybit_testnet=_env_bool("BYBIT_TESTNET", True),
            paper_trading=_env_bool("PAPER_TRADING", True),
            category=os.getenv("BYBIT_CATEGORY", "linear"),
            account_type=os.getenv("BYBIT_ACCOUNT_TYPE", "UNIFIED"),
            symbols=_env_list("SYMBOLS", ("BTCUSDT", "ETHUSDT")),
            interval=os.getenv("INTERVAL", "15"),
            ohlcv_limit=_env_int("OHLCV_LIMIT", 250),
            poll_seconds=_env_int("POLL_SECONDS", 60),
            auto_start=_env_bool("AUTO_START", False),
            initial_balance=_env_float("INITIAL_BALANCE", 10_000.0),
            risk_per_trade=_env_float("RISK_PER_TRADE", 0.03),
            leverage=_env_float("LEVERAGE", 2.0),
            max_open_positions=_env_int("MAX_OPEN_POSITIONS", 1),
            daily_loss_limit=_env_float("DAILY_LOSS_LIMIT", 0.20),
            max_drawdown_limit=_env_float("MAX_DRAWDOWN_LIMIT", 0.40),
            rsi_long=_env_float("RSI_LONG", 35.0),
            rsi_short=_env_float("RSI_SHORT", 65.0),
            adx_filter=_env_float("ADX_FILTER", 25.0),
            flat_adx=_env_float("FLAT_ADX", 20.0),
            atr_min_pct=_env_float("ATR_MIN_PCT", 0.001),
            atr_multiplier=_env_float("ATR_MULTIPLIER", 2.0),
            partial_take_fraction=_env_float("PARTIAL_TAKE_FRACTION", 0.40),
            fee_rate=_env_float("FEE_RATE", 0.0006),
            slippage_pct=_env_float("SLIPPAGE_PCT", 0.0005),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
            db_path=Path(os.getenv("DB_PATH", "data/trades.db")),
            log_dir=Path(os.getenv("LOG_DIR", "data/logs")),
        )
        settings.validate()
        settings.ensure_directories()
        return settings

    def validate(self) -> None:
        if not self.symbols:
            raise ValueError("SYMBOLS must contain at least one market symbol")
        if not self.min_risk_per_trade <= self.risk_per_trade <= self.max_risk_per_trade:
            raise ValueError("RISK_PER_TRADE must be between 0.03 and 0.08")
        if self.max_open_positions != 1:
            raise ValueError("MAX_OPEN_POSITIONS must be 1 by project risk rules")
        if not 0.30 <= self.partial_take_fraction <= 0.50:
            raise ValueError("PARTIAL_TAKE_FRACTION must be between 0.30 and 0.50")
        if self.leverage <= 0:
            raise ValueError("LEVERAGE must be positive")
        if self.atr_multiplier <= 0:
            raise ValueError("ATR_MULTIPLIER must be positive")
        if not self.paper_trading and (not self.bybit_api_key or not self.bybit_api_secret):
            raise ValueError("Live trading requires BYBIT_API_KEY and BYBIT_API_SECRET")

    def ensure_directories(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

