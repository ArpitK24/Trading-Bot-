"""Input validation for the trading bot CLI.

We validate every CLI input up front so that the network layer is only
ever called with sane, well-formed data. Each validator raises a
``ValidationError`` with a clear, user-friendly message on failure.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from .logging_config import get_logger

logger = get_logger("trading_bot.validators")


class ValidationError(ValueError):
    """Raised when user input fails validation."""


VALID_SIDES = {"BUY", "SELL"}
VALID_ORDER_TYPES = {"MARKET", "LIMIT", "STOP_MARKET", "STOP"}
TIME_IN_FORCE = {"GTC", "IOC", "FOK", "GTX"}


def _to_decimal(value: Any, field: str) -> Decimal:
    """Convert raw CLI value to ``Decimal``; reject anything not numeric."""
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError) as exc:
        raise ValidationError(f"{field!r} must be a number, got {value!r}") from exc


def validate_symbol(symbol: str) -> str:
    """Symbols are uppercase alphanumeric, usually 6-12 chars (e.g. BTCUSDT)."""
    if not symbol or not isinstance(symbol, str):
        raise ValidationError("symbol is required")
    cleaned = symbol.strip().upper()
    if not cleaned.isalnum():
        raise ValidationError(
            f"symbol {symbol!r} is invalid: only letters and digits are allowed"
        )
    if not (6 <= len(cleaned) <= 20):
        raise ValidationError(
            f"symbol {cleaned!r} length looks wrong (expected 6-20 chars)"
        )
    return cleaned


def validate_side(side: str) -> str:
    cleaned = (side or "").strip().upper()
    if cleaned not in VALID_SIDES:
        raise ValidationError(
            f"side must be one of {sorted(VALID_SIDES)}, got {side!r}"
        )
    return cleaned


def validate_order_type(order_type: str) -> str:
    cleaned = (order_type or "").strip().upper()
    if cleaned not in VALID_ORDER_TYPES:
        raise ValidationError(
            f"order type must be one of {sorted(VALID_ORDER_TYPES)}, got {order_type!r}"
        )
    return cleaned


def validate_quantity(quantity: Any) -> Decimal:
    qty = _to_decimal(quantity, "quantity")
    if qty <= 0:
        raise ValidationError("quantity must be greater than zero")
    # Futures testnet minimum notional is 100 USDT, but we don't enforce
    # that here because the user's price choice determines notional.
    if qty.as_tuple().exponent < -8:  # cap precision
        raise ValidationError("quantity supports at most 8 decimal places")
    return qty


def validate_price(price: Any, *, required: bool = True, field: str = "price") -> Decimal:
    value = _to_decimal(price, field) if price is not None else None
    if value is None:
        if required:
            raise ValidationError(f"{field} is required for LIMIT/STOP orders")
        return Decimal("0")
    if value <= 0:
        raise ValidationError(f"{field} must be greater than zero")
    return value


def validate_time_in_force(tif: str | None) -> str:
    if not tif:
        return "GTC"
    cleaned = tif.strip().upper()
    if cleaned not in TIME_IN_FORCE:
        raise ValidationError(
            f"time-in-force must be one of {sorted(TIME_IN_FORCE)}, got {tif!r}"
        )
    return cleaned


def validate_stop_price(price: Any) -> Decimal:
    return validate_price(price, required=True, field="stop_price")


def validate_order_request(payload: dict) -> dict:
    """Validate a full order request payload and return a normalized dict.

    Returns a new dict with parsed decimals and uppercase strings.
    """
    if not isinstance(payload, dict):
        raise ValidationError("payload must be a dict")

    symbol = validate_symbol(payload.get("symbol", ""))
    side = validate_side(payload.get("side", ""))
    order_type = validate_order_type(payload.get("order_type", ""))
    quantity = validate_quantity(payload.get("quantity"))

    normalized: dict[str, Any] = {
        "symbol": symbol,
        "side": side,
        "order_type": order_type,
        "quantity": quantity,
    }

    if order_type == "LIMIT":
        normalized["price"] = validate_price(payload.get("price"))
        normalized["time_in_force"] = validate_time_in_force(payload.get("time_in_force"))
    elif order_type in {"STOP", "STOP_MARKET"}:
        normalized["price"] = validate_price(payload.get("price"))
        normalized["stop_price"] = validate_stop_price(payload.get("stop_price"))
        normalized["time_in_force"] = validate_time_in_force(payload.get("time_in_force"))
    elif order_type == "MARKET" and payload.get("price") is not None:
        # Optional price quote for display only; server doesn't need it.
        normalized["price"] = validate_price(payload.get("price"), required=False)

    logger.debug("Validated order request: %s", repr(normalized))
    return normalized
