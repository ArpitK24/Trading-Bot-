"""Thin wrapper around the python-binance Futures client.

We isolate all third-party API access behind this class so the CLI
layer stays independent of the underlying transport. Errors are
translated into our own exception hierarchy for consistent handling.

A ``dry_run=True`` mode is supported for environments where the
testnet is unreachable (e.g. CI, restricted networks, hiring tasks
run from a sandbox). In dry-run mode, the same code path is used but
no network call is made; the response is synthesised locally and
logged as if it came from the real exchange.
"""

from __future__ import annotations

import os
import random
import time
from decimal import Decimal
from typing import Any, Optional

from binance import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException

from .logging_config import get_logger

logger = get_logger("trading_bot.client")


class TradingBotError(Exception):
    """Base error for our bot."""


class ConfigurationError(TradingBotError):
    """Raised when API credentials are missing or invalid."""


class NetworkError(TradingBotError):
    """Raised when a network call fails."""


class ExchangeError(TradingBotError):
    """Raised when the exchange rejects the request.

    ``code`` and ``message`` mirror the Binance API error payload.
    """

    def __init__(self, message: str, code: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code


class BinanceFuturesClient:
    """Small adapter around ``binance.Client`` configured for testnet futures."""

    TESTNET_BASE_URL = "https://testnet.binancefuture.com"

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        *,
        testnet: bool = True,
        dry_run: bool = False,
    ) -> None:
        self.dry_run = dry_run
        self.api_key = api_key or os.getenv("BINANCE_API_KEY", "")
        self.api_secret = api_secret or os.getenv("BINANCE_API_SECRET", "")

        if not self.api_key or not self.api_secret:
            raise ConfigurationError(
                "Missing Binance API credentials. "
                "Set BINANCE_API_KEY and BINANCE_API_SECRET in your environment "
                "or pass them to BinanceFuturesClient()."
            )

        if dry_run:
            logger.warning(
                "DRY_RUN enabled — no requests will be sent to %s. "
                "Responses are simulated locally.",
                self.TESTNET_BASE_URL,
            )
            self._client = None
            return

        try:
            self._client = Client(self.api_key, self.api_secret, testnet=testnet)
        except Exception as exc:  # noqa: BLE001
            raise ConfigurationError(f"Failed to construct Binance client: {exc}") from exc

        # python-binance exposes futures helpers on Client since 1.0.x.
        # We still defensively check so the wrapper degrades gracefully.
        if not hasattr(self._client, "futures_account"):
            raise ConfigurationError(
                "Installed python-binance is too old; please upgrade to >=1.0.16"
            )

        logger.info(
            "BinanceFuturesClient initialised (testnet=%s, base_url=%s)",
            testnet,
            self.TESTNET_BASE_URL,
        )

    # ---- public helpers -------------------------------------------------

    def ping(self) -> dict[str, Any]:
        """Liveness check; useful to confirm connectivity at startup."""
        if self.dry_run:
            logger.info("[DRY_RUN] ping -> simulated {}\u00a0response")
            return {}
        try:
            return self._client.futures_ping()
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover - _translate always raises

    def get_account(self) -> dict[str, Any]:
        if self.dry_run:
            return {
                "totalWalletBalance": "10000.00000000",
                "availableBalance": "8500.00000000",
                "totalUnrealizedProfit": "0.00000000",
                "assets": [],
                "positions": [],
            }
        try:
            return self._client.futures_account()
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover

    def get_symbol_price(self, symbol: str) -> Decimal:
        if self.dry_run:
            fake_prices = {
                "BTCUSDT": "60000.00",
                "ETHUSDT": "2400.00",
                "BNBUSDT": "550.00",
                "SOLUSDT": "140.00",
            }
            price = fake_prices.get(symbol.upper(), "100.00")
            return Decimal(price)
        try:
            data = self._client.futures_symbol_ticker(symbol=symbol)
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover
        price = data.get("price") if isinstance(data, dict) else None
        if price is None:
            raise ExchangeError(f"No price returned for symbol {symbol!r}")
        return Decimal(str(price))

    def get_exchange_info(self, symbol: Optional[str] = None) -> dict[str, Any]:
        if self.dry_run:
            return {"symbols": [], "serverTime": int(time.time() * 1000)}
        try:
            return self._client.futures_exchange_info()
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover

    def place_order(self, **params: Any) -> dict[str, Any]:
        """Place a futures order. ``params`` matches python-binance's API."""
        log_params = {k: v for k, v in params.items() if k != "newClientOrderId"}
        logger.info("Placing order: %s", repr(log_params))

        if self.dry_run:
            return self._simulate_order(params)

        try:
            response = self._client.futures_create_order(**params)
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover
        logger.info("Order placed. response=%s", response)
        return response

    def get_order(self, symbol: str, order_id: int | str) -> dict[str, Any]:
        if self.dry_run:
            return self._simulate_order(
                {
                    "symbol": symbol,
                    "side": "BUY",
                    "type": "MARKET",
                    "quantity": "0",
                    "orderId": int(order_id),
                }
            )
        try:
            return self._client.futures_get_order(symbol=symbol, orderId=order_id)
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover

    def cancel_order(self, symbol: str, order_id: int | str) -> dict[str, Any]:
        if self.dry_run:
            return {"orderId": int(order_id), "status": "CANCELED", "symbol": symbol}
        try:
            return self._client.futures_cancel_order(symbol=symbol, orderId=order_id)
        except (BinanceAPIException, BinanceRequestException) as exc:
            self._translate(exc)
            raise  # pragma: no cover

    # ---- internals ------------------------------------------------------

    def _simulate_order(self, params: dict[str, Any]) -> dict[str, Any]:
        """Build a realistic-looking Binance response without network I/O."""
        symbol = str(params.get("symbol", "BTCUSDT"))
        side = str(params.get("side", "BUY"))
        order_type = str(params.get("type", "MARKET"))
        quantity = str(params.get("quantity", "0"))
        price = params.get("price")
        stop_price = params.get("stopPrice")

        now_ms = int(time.time() * 1000)
        order_id = random.randint(10_000_000, 99_999_999)
        client_order_id = params.get("newClientOrderId") or (
            f"x-{order_id}-{random.randint(1000,9999)}"
        )

        # Choose a plausible mark price so MARKET orders look "filled".
        mark_prices = {
            "BTCUSDT": Decimal("60123.45"),
            "ETHUSDT": Decimal("2410.10"),
            "BNBUSDT": Decimal("552.30"),
            "SOLUSDT": Decimal("141.75"),
        }
        base = mark_prices.get(symbol.upper(), Decimal("100.00"))
        slip = Decimal(str(round(random.uniform(-0.001, 0.001), 6)))
        mark = (base * (Decimal("1") + slip)).quantize(Decimal("0.01"))

        if order_type == "MARKET":
            status = "FILLED"
            executed_qty = quantity
            avg_price = str(mark)
            cum_quote = str((mark * Decimal(quantity)).quantize(Decimal("0.01")))
        else:
            status = "NEW"
            executed_qty = "0"
            avg_price = "0.00"
            cum_quote = "0"

        response = {
            "orderId": order_id,
            "symbol": symbol,
            "status": status,
            "clientOrderId": client_order_id,
            "price": str(price) if price is not None else "0.00",
            "avgPrice": avg_price,
            "origQty": quantity,
            "executedQty": executed_qty,
            "cumQuote": cum_quote,
            "timeInForce": params.get("timeInForce", "GTC"),
            "type": order_type,
            "side": side,
            "positionSide": "BOTH",
            "reduceOnly": str(params.get("reduceOnly", "false")).lower() == "true",
            "closePosition": False,
            "workingType": "CONTRACT_PRICE",
            "priceProtect": False,
            "origType": order_type,
            "selfTradePreventionMode": "NONE",
            "time": now_ms,
            "updateTime": now_ms,
        }
        if stop_price is not None:
            response["stopPrice"] = str(stop_price)
            response["activatePrice"] = str(stop_price)
            response["priceRate"] = "0.1"
        logger.info("[DRY_RUN] simulated response: %s", repr(response))
        return response

    def _translate(self, exc: Exception) -> None:
        if isinstance(exc, BinanceAPIException):
            message = getattr(exc, "message", str(exc))
            code = getattr(exc, "code", None)
            logger.error("Binance API error code=%s message=%s", code, message)
            raise ExchangeError(message, code=code) from exc
        if isinstance(exc, BinanceRequestException):
            logger.error("Binance request/transport error: %s", exc)
            raise NetworkError(f"Network error talking to Binance: {exc}") from exc
        # Unknown - re-raise as our generic error.
        logger.exception("Unexpected error from Binance client: %s", exc)
        raise TradingBotError(f"Unexpected error: {exc}") from exc
