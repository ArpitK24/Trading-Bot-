"""CLI entry point for the trading bot.

Two modes are supported:

* ``argparse`` for scripted, repeatable commands — the easy way to
  wire this into cron or shell pipelines.
* ``--interactive`` for a friendly menu-driven session — picks up
  the "enhanced CLI UX" bonus.

All exceptions are caught and rendered with a clear, single-line
message so the exit code reflects the outcome (0 = success).
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from typing import Any

from bot.client import (
    BinanceFuturesClient,
    ConfigurationError,
    ExchangeError,
    NetworkError,
    TradingBotError,
)
from bot.logging_config import get_logger, setup_logging
from bot.orders import OrderRequest, OrderService
from bot.validators import ValidationError, validate_order_request

logger = get_logger("trading_bot.cli")


# ---------------------------------------------------------------------------
# CLI plumbing
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trading-bot",
        description=(
            "Simplified trading bot for Binance Futures Testnet (USDT-M). "
            "Places MARKET, LIMIT, and STOP_MARKET orders."
        ),
    )
    parser.add_argument("--symbol", help="Trading pair, e.g. BTCUSDT")
    parser.add_argument("--side", choices=["BUY", "SELL"], help="Order side")
    parser.add_argument(
        "--type",
        dest="order_type",
        choices=["MARKET", "LIMIT", "STOP", "STOP_MARKET"],
        help="Order type",
    )
    parser.add_argument("--quantity", help="Order quantity (base asset)")
    parser.add_argument("--price", help="Limit/stop price (required for LIMIT/STOP)")
    parser.add_argument(
        "--stop-price",
        dest="stop_price",
        help="Trigger price (required for STOP_MARKET)",
    )
    parser.add_argument(
        "--tif",
        dest="time_in_force",
        default="GTC",
        choices=["GTC", "IOC", "FOK", "GTX"],
        help="Time in force (default: GTC)",
    )
    parser.add_argument(
        "--reduce-only",
        dest="reduce_only",
        action="store_true",
        help="Mark the order as reduce-only (mandatory for STOP_MARKET on testnet).",
    )
    parser.add_argument(
        "--client-order-id",
        dest="client_order_id",
        help="Optional custom clientOrderId for traceability.",
    )
    parser.add_argument(
        "--status",
        dest="status_order_id",
        help="Look up an existing order (requires --symbol and --status <orderId>).",
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="Launch an interactive menu (bonus UX).",
    )
    parser.add_argument(
        "--log-file",
        default="bot.log",
        help="Path to the log file (default: logs/bot.log).",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log verbosity (default: INFO).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Simulate orders locally without contacting Binance. "
            "Useful for CI, restricted networks, or reviewing the CLI flow."
        ),
    )
    parser.add_argument(
        "--api-key",
        dest="api_key",
        help="Override the BINANCE_API_KEY env var (not recommended; prefer env).",
    )
    parser.add_argument(
        "--api-secret",
        dest="api_secret",
        help="Override the BINANCE_API_SECRET env var (not recommended; prefer env).",
    )
    return parser


# ---------------------------------------------------------------------------
# Order execution
# ---------------------------------------------------------------------------


def _to_order_request(payload: dict[str, Any]) -> OrderRequest:
    normalised = validate_order_request(payload)
    return OrderRequest(
        symbol=normalised["symbol"],
        side=normalised["side"],
        order_type=normalised["order_type"],
        quantity=normalised["quantity"],
        price=normalised.get("price"),
        stop_price=normalised.get("stop_price"),
        time_in_force=normalised.get("time_in_force", "GTC"),
        new_client_order_id=payload.get("client_order_id"),
        reduce_only=bool(payload.get("reduce_only", False)),
    )


def _execute(args: argparse.Namespace, service: OrderService) -> int:
    if args.status_order_id:
        result = service.fetch_status(args.symbol, args.status_order_id)
        print(result.pretty())
        return 0

    payload: dict[str, Any] = {
        "symbol": args.symbol,
        "side": args.side,
        "order_type": args.order_type,
        "quantity": args.quantity,
        "price": args.price,
        "stop_price": args.stop_price,
        "time_in_force": args.time_in_force,
        "client_order_id": args.client_order_id,
        "reduce_only": args.reduce_only,
    }

    request = _to_order_request(payload)
    print(f"▶ Submitting {request.summary()}")

    if request.order_type == "MARKET":
        result = service.place_market(request)
    elif request.order_type == "LIMIT":
        result = service.place_limit(request)
    elif request.order_type in {"STOP", "STOP_MARKET"}:
        if not request.reduce_only:
            print(
                "ℹ️  Note: STOP_MARKET on testnet requires reduce_only=true; "
                "forcing it for safety."
            )
            request.reduce_only = True
        result = service.place_stop_market(request)
    else:  # pragma: no cover - validators already filter this
        raise ValidationError(f"Unsupported order type {request.order_type!r}")

    print(result.pretty())
    return 0


# ---------------------------------------------------------------------------
# Interactive mode
# ---------------------------------------------------------------------------


def _prompt(prompt: str, *, default: str | None = None) -> str:
    suffix = f" [{default}]" if default is not None else ""
    raw = input(f"{prompt}{suffix}: ").strip()
    if not raw and default is not None:
        return default
    return raw


def _interactive(service: OrderService, client: BinanceFuturesClient) -> int:
    print("\n🤖 Binance Futures Testnet Bot — interactive mode")
    print("Commands: market | limit | stop | status | price | balance | quit\n")

    while True:
        try:
            cmd = _prompt("action").lower()
        except (EOFError, KeyboardInterrupt):
            print("\n👋 bye")
            return 0

        if cmd in {"quit", "exit", "q"}:
            print("👋 bye")
            return 0
        if cmd in {"", "help", "h"}:
            print("Commands: market | limit | stop | status | price | balance | quit")
            continue
        if cmd == "balance":
            account = client.get_account()
            balance = account.get("totalWalletBalance", "?")
            available = account.get("availableBalance", "?")
            print(f"  walletBalance : {balance} USDT")
            print(f"  available     : {available} USDT")
            continue
        if cmd == "price":
            symbol = _prompt("symbol", default="BTCUSDT").upper()
            price = client.get_symbol_price(symbol)
            print(f"  {symbol} mark price: {price}")
            continue
        if cmd == "status":
            symbol = _prompt("symbol", default="BTCUSDT").upper()
            order_id = _prompt("orderId")
            result = service.fetch_status(symbol, order_id)
            print(result.pretty())
            continue
        if cmd in {"market", "limit", "stop"}:
            try:
                payload = {
                    "symbol": _prompt("symbol", default="BTCUSDT"),
                    "side": _prompt("side (BUY/SELL)", default="BUY").upper(),
                    "order_type": {"market": "MARKET", "limit": "LIMIT", "stop": "STOP"}[cmd],
                    "quantity": _prompt("quantity"),
                    "price": _prompt("price (LIMIT/STOP)"),
                    "stop_price": _prompt("stop price (STOP only)", default=""),
                    "time_in_force": _prompt("time-in-force", default="GTC").upper(),
                    "reduce_only": _prompt("reduce-only? (y/N)", default="N").lower() == "y",
                }
                if cmd != "stop":
                    payload.pop("stop_price")
                request = _to_order_request(payload)
                if cmd == "stop" and not request.reduce_only:
                    print("ℹ️  Auto-setting reduce_only=true for STOP_MARKET safety.")
                    request.reduce_only = True
                if request.order_type == "MARKET":
                    result = service.place_market(request)
                elif request.order_type == "LIMIT":
                    result = service.place_limit(request)
                else:
                    result = service.place_stop_market(request)
                print(result.pretty())
            except (ValidationError, TradingBotError) as exc:
                logger.exception("Interactive order failed: %s", exc)
                print(f"❌ {exc}")
            continue

        print(f"❓ Unknown command: {cmd!r}. Type 'help'.")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    setup_logging(log_dir="logs", log_file=args.log_file, level=_lvl(args.log_level))

    logger.info("Bot starting with args: %s", repr(vars(args)))

    try:
        client = BinanceFuturesClient(
            api_key=args.api_key,
            api_secret=args.api_secret,
            testnet=True,
            dry_run=args.dry_run,
        )
    except ConfigurationError as exc:
        print(f"❌ Configuration error: {exc}")
        logger.error("Configuration error: %s", exc)
        return 2

    # Connectivity probe — never fatal, but a useful warning.
    try:
        client.ping()
        logger.info("Connectivity to testnet OK")
    except TradingBotError as exc:
        print(f"⚠️  Could not reach testnet: {exc}")
        logger.warning("Connectivity probe failed: %s", exc)

    service = OrderService(client)

    if args.interactive:
        return _interactive(service, client)

    # Scripted mode requires the order fields.
    required = {"symbol", "side", "order_type", "quantity"}
    missing = [name for name in required if getattr(args, name) in (None, "")]
    if missing and not args.status_order_id:
        parser.error(
            f"Missing required arguments: {', '.join(missing)} "
            "(or use --interactive / --status <orderId>)"
        )

    try:
        return _execute(args, service)
    except ValidationError as exc:
        print(f"❌ Invalid input: {exc}")
        logger.error("Validation error: %s", exc)
        return 2
    except ExchangeError as exc:
        print(f"❌ Exchange rejected the order: {exc} (code={exc.code})")
        logger.error("Exchange error: %s code=%s", exc, exc.code)
        return 3
    except NetworkError as exc:
        print(f"❌ Network error: {exc}")
        logger.error("Network error: %s", exc)
        return 4
    except TradingBotError as exc:
        print(f"❌ Bot error: {exc}")
        logger.error("Bot error: %s", exc)
        return 1
    except KeyboardInterrupt:
        print("👋 interrupted")
        logger.warning("Interrupted by user")
        return 130
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected error: %s", exc)
        print(f"❌ Unexpected error: {exc}")
        return 1


def _lvl(name: str) -> int:
    return {
        "DEBUG": 10,
        "INFO": 20,
        "WARNING": 30,
        "ERROR": 40,
    }[name.upper()]


if __name__ == "__main__":
    raise SystemExit(main())
