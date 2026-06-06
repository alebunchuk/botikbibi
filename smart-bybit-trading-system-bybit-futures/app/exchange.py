from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pandas as pd

from app.config import Settings
from app.models import Side

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class OrderResult:
    order_id: str
    order_link_id: str
    symbol: str
    side: str
    quantity: float
    average_price: float | None
    raw: dict[str, Any]


class BybitExchange:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.paper_trading = settings.paper_trading
        self._session: Any | None = None
        self._base_url = "https://api-testnet.bybit.com" if settings.bybit_testnet else "https://api.bybit.com"
        self._init_session()

    def _init_session(self) -> None:
        try:
            from pybit.unified_trading import HTTP
        except ImportError:
            if not self.paper_trading:
                raise RuntimeError("pybit is required for live trading. Install dependencies from requirements.txt")
            logger.info("pybit is not installed; public OHLCV will use direct REST requests")
            return

        session_kwargs: dict[str, Any] = {"testnet": self.settings.bybit_testnet}
        if self.settings.bybit_api_key and self.settings.bybit_api_secret:
            session_kwargs["api_key"] = self.settings.bybit_api_key
            session_kwargs["api_secret"] = self.settings.bybit_api_secret
        self._session = HTTP(**session_kwargs)

    def _retry(self, func: Any, *args: Any, **kwargs: Any) -> Any:
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                return func(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - exchange libraries raise mixed exception types.
                last_error = exc
                sleep_seconds = min(2**attempt, 8)
                logger.warning("Bybit request failed on attempt %s/3: %s", attempt, exc)
                time.sleep(sleep_seconds)
        raise RuntimeError(f"Bybit request failed after retries: {last_error}") from last_error

    def get_ohlcv(self, symbol: str, interval: str | None = None, limit: int | None = None) -> pd.DataFrame:
        interval = interval or self.settings.interval
        limit = limit or self.settings.ohlcv_limit

        if self._session is not None:
            response = self._retry(
                self._session.get_kline,
                category=self.settings.category,
                symbol=symbol,
                interval=interval,
                limit=limit,
            )
        else:
            try:
                import requests
            except ImportError as exc:
                raise RuntimeError("requests is required for direct REST OHLCV requests") from exc
            response = self._retry(
                requests.get,
                f"{self._base_url}/v5/market/kline",
                params={
                    "category": self.settings.category,
                    "symbol": symbol,
                    "interval": interval,
                    "limit": limit,
                },
                timeout=15,
            ).json()

        if str(response.get("retCode", "0")) != "0":
            raise RuntimeError(f"Bybit kline error: {response.get('retMsg', response)}")

        rows = response["result"]["list"]
        df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume", "turnover"])
        df["timestamp"] = pd.to_datetime(pd.to_numeric(df["timestamp"]), unit="ms", utc=True)
        for column in ("open", "high", "low", "close", "volume", "turnover"):
            df[column] = pd.to_numeric(df[column], errors="coerce")
        return df.sort_values("timestamp").reset_index(drop=True)

    def get_balance(self) -> float:
        if self.paper_trading:
            return self.settings.initial_balance
        if self._session is None:
            raise RuntimeError("pybit session is not initialized")
        response = self._retry(self._session.get_wallet_balance, accountType=self.settings.account_type, coin="USDT")
        if str(response.get("retCode", "0")) != "0":
            raise RuntimeError(f"Bybit balance error: {response.get('retMsg', response)}")
        coins = response["result"]["list"][0]["coin"]
        usdt = next((coin for coin in coins if coin["coin"] == "USDT"), None)
        if usdt is None:
            raise RuntimeError("USDT balance was not returned by Bybit")
        return float(usdt.get("walletBalance") or usdt.get("equity") or 0.0)

    def get_open_positions(self, symbol: str | None = None) -> list[dict[str, Any]]:
        if self.paper_trading:
            return []
        if self._session is None:
            raise RuntimeError("pybit session is not initialized")

        params: dict[str, Any] = {"category": self.settings.category}
        if symbol:
            params["symbol"] = symbol
        elif self.settings.category == "linear":
            params["settleCoin"] = "USDT"
        response = self._retry(self._session.get_positions, **params)
        if str(response.get("retCode", "0")) != "0":
            raise RuntimeError(f"Bybit positions error: {response.get('retMsg', response)}")
        positions = response.get("result", {}).get("list", [])
        return [position for position in positions if abs(float(position.get("size") or 0)) > 0]

    def set_leverage(self, symbol: str, leverage: float) -> None:
        if self.paper_trading:
            logger.info("Paper mode: leverage for %s set to %.2f", symbol, leverage)
            return
        if self._session is None:
            raise RuntimeError("pybit session is not initialized")
        self._retry(
            self._session.set_leverage,
            category=self.settings.category,
            symbol=symbol,
            buyLeverage=str(leverage),
            sellLeverage=str(leverage),
        )

    def place_market_order(
        self,
        symbol: str,
        side: Side,
        quantity: float,
        reduce_only: bool = False,
        order_link_id: str | None = None,
        reference_price: float | None = None,
    ) -> OrderResult:
        link_id = order_link_id or f"sbs-{symbol}-{int(time.time())}-{uuid4().hex[:8]}"
        order_side = side.close_order_side if reduce_only else side.open_order_side

        if self.paper_trading:
            logger.info(
                "Paper order: symbol=%s side=%s qty=%.8f reduceOnly=%s link=%s",
                symbol,
                order_side,
                quantity,
                reduce_only,
                link_id,
            )
            return OrderResult(
                order_id=f"paper-{uuid4().hex}",
                order_link_id=link_id,
                symbol=symbol,
                side=order_side,
                quantity=quantity,
                average_price=reference_price,
                raw={"paper": True, "reduceOnly": reduce_only},
            )

        if self._session is None:
            raise RuntimeError("pybit session is not initialized")
        response = self._retry(
            self._session.place_order,
            category=self.settings.category,
            symbol=symbol,
            side=order_side,
            orderType="Market",
            qty=self._format_quantity(quantity),
            reduceOnly=reduce_only,
            orderLinkId=link_id,
        )
        if str(response.get("retCode", "0")) != "0":
            raise RuntimeError(f"Bybit order error: {response.get('retMsg', response)}")
        result = response.get("result", {})
        return OrderResult(
            order_id=str(result.get("orderId", "")),
            order_link_id=str(result.get("orderLinkId", link_id)),
            symbol=symbol,
            side=order_side,
            quantity=quantity,
            average_price=None,
            raw=response,
        )

    @staticmethod
    def _format_quantity(quantity: float) -> str:
        return f"{quantity:.6f}".rstrip("0").rstrip(".")
