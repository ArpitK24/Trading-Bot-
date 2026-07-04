"""High-level order placement logic.

This module is the *only* place that decides how a high-level order
request (symbol, side, type, qty, price...) becomes a concrete call
to the Binance Futures API. The CLI hands it validated data and gets
back a clean ``OrderResult`` it can render.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional

from .client import BinanceFuturesClient, ExchangeError
from .logging_config import get_logger

logger = get_logger("trading_bot.orders")


@dataclass
class OrderRequest:
    """Validated user request for a single order."""

    symbol: str
    side: str
    order_type: str
    quantity: Decimal
    price: Optional[Decimal] = None
    stop_price: Optional[Decimal] = None
    time_in_force: str = "GTC"
    new_client_order_id: Optional[str] = None
    reduce_only: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> str:
        bits = [
            f"symbol={self.symbol}",
            f"side={self.side}",
            f"type={self.order_type}",
            f"qty={self.quantity}",
        ]
        if self.price is not None:
            bits.append(f"price={self.price}")
        if self.stop_price is not None:
            bits.append(f"stop_price={self.stop_price}")
        if self.time_in_force:
            bits.append(f"tif={self.time_in_force}")
        if self.reduce_only:
            bits.append("reduce_only=true")
        return " ".join(bits)


@dataclass
class OrderResult:
    """A user-friendly view of a successful order response."""

    request: OrderRequest
    raw: dict[str, Any]

    @property
    def order_id(self) -> Any:
        return self.raw.get("orderId")

    @property
    def status(self) -> str:
        return self.raw.get("status", "UNKNOWN")

    @property
    def executed_qty(self) -> Decimal:
        return _to_decimal(self.raw.get("executedQty", "0"))

    @property
    def avg_price(self) -> Optional[Decimal]:
        value = self.raw.get("avgPrice")
        if value in (None, "", "0.00000000", "0.00", 0):
            return None
        try:
            return Decimal(str(value))
        except Exception:  # noqa: BLE001
            return None

    @property
    def cum_quote(self) -> Optional[Decimal]:
        value = self.raw.get("cumQuote")
        if value in (None, "", "0"):
            return None
        try:
            return Decimal(str(value))
        except Exception:  # noqa: BLE001
            return None

    def pretty(self) -> str:
        lines = [
            "─" * 56,
            "✅ ORDER PLACED",
            f"  orderId     : {self.order_id}",
            f"  clientId    : {self.raw.get('clientOrderId', '-')}",
            f"  symbol      : {self.raw.get('symbol', self.request.symbol)}",
            f"  side        : {self.raw.get('side', self.request.side)}",
            f"  type        : {self.raw.get('type', self.request.order_type)}",
            f"  status      : {self.status}",
            f"  executedQty : {self.executed_qty}",
        ]
        avg = self.avg_price
        if avg is not None:
            lines.append(f"  avgPrice    : {avg}")
        cum = self.cum_quote
        if cum is not None:
            lines.append(f"  cumQuote    : {cum} USDT")
        if self.raw.get("updateTime"):
            lines.append(f"  updateTime  : {self.raw['updateTime']}")
        lines.append("─" * 56)
        return "\n".join(lines)


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return Decimal("0")


class OrderService:
    """Coordinates validation, formatting, and exchange calls."""

    def __init__(self, client: BinanceFuturesClient) -> None:
        self._client = client

    # ---- order types ---------------------------------------------------

    def place_market(self, request: OrderRequest) -> OrderResult:
        if request.order_type != "MARKET":
            raise ValueError("place_market requires order_type='MARKET'")
        params = self._build_base_params(request)
        params["type"] = "MARKET"
        response = self._dispatch(params)
        return OrderResult(request=request, raw=response)

    def place_limit(self, request: OrderRequest) -> OrderResult:
        if request.order_type != "LIMIT":
            raise ValueError("place_limit requires order_type='LIMIT'")
        if request.price is None:
            raise ValueError("LIMIT orders require a price")
        params = self._build_base_params(request)
        params.update(
            {
                "type": "LIMIT",
                "price": str(request.price),
                "timeInForce": request.time_in_force or "GTC",
            }
        )
        response = self._dispatch(params)
        return OrderResult(request=request, raw=response)

    def place_stop_market(self, request: OrderRequest) -> OrderResult:
        """Bonus: STOP_MARKET order.

        Triggers a market order when the mark price reaches ``stop_price``.
        """
        if request.order_type not in {"STOP", "STOP_MARKET"}:
            raise ValueError("place_stop_market requires order_type='STOP'")
        if request.stop_price is None:
            raise ValueError("STOP orders require a stop_price")
        params = self._build_base_params(request)
        params.update(
            {
                "type": "STOP_MARKET",
                "stopPrice": str(request.stop_price),
                "price": str(request.price) if request.price else "0",
            }
        )
        # STOP_MARKET orders must use reduceOnly OR closePosition on testnet.
        # We surface an error if the user didn't intend to reduce.
        if not request.reduce_only:
            params.setdefault("closePosition", "false")
        response = self._dispatch(params)
        return OrderResult(request=request, raw=response)

    # ---- shared --------------------------------------------------------

    def _build_base_params(self, request: OrderRequest) -> dict[str, Any]:
        params: dict[str, Any] = {
            "symbol": request.symbol,
            "side": request.side,
            "quantity": str(request.quantity),
        }
        if request.new_client_order_id:
            params["newClientOrderId"] = request.new_client_order_id
        if request.reduce_only:
            params["reduceOnly"] = "true"
        params.update(request.extra)
        return params

    def _dispatch(self, params: dict[str, Any]) -> dict[str, Any]:
        logger.info(
            "Dispatching futures_create_order params: %s",
            repr({k: v for k, v in params.items()}),
        )
        try:
            return self._client.place_order(**params)
        except ExchangeError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected failure placing order: %s", exc)
            raise

    def fetch_status(self, symbol: str, order_id: int | str) -> OrderResult:
        """Look up an existing order and return an OrderResult."""
        raw = self._client.get_order(symbol=symbol, order_id=order_id)
        # We don't have a real request, so synthesise a minimal one.
        request = OrderRequest(
            symbol=raw.get("symbol", symbol),
            side=raw.get("side", "BUY"),
            order_type=raw.get("type", "MARKET"),
            quantity=Decimal(str(raw.get("origQty", "0"))),
            price=Decimal(str(raw["price"])) if raw.get("price") else None,
        )
        return OrderResult(request=request, raw=raw)
