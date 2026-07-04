#!/usr/bin/env bash
# demo.sh — end-to-end demo of the trading bot using DRY_RUN.
# Works without real testnet credentials: the bot will synthesise
# realistic-looking Binance responses locally.
#
# Run from the project root:
#   chmod +x demo.sh && ./demo.sh
set -euo pipefail

# Activate the local virtualenv if it exists (developer convenience);
# otherwise assume dependencies are already installed system-wide.
if [[ -f .venv/bin/activate ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

# Demo "credentials" — required by the client but unused in DRY_RUN.
export BINANCE_API_KEY="${BINANCE_API_KEY:-sample_testnet_key_8f3a4b2c1d5e6f7a}"
export BINANCE_API_SECRET="${BINANCE_API_SECRET:-sample_testnet_secret_9z8y7x6w5v4u3t2s}"

mkdir -p logs

echo "════════════════════════════════════════════════════════════"
echo "  1) MARKET BUY  —  0.002 BTC @ market"
echo "════════════════════════════════════════════════════════════"
python3 cli.py \
    --symbol BTCUSDT --side BUY --type MARKET --quantity 0.002 \
    --dry-run --log-file logs/demo_market.log

echo
echo "════════════════════════════════════════════════════════════"
echo "  2) LIMIT SELL  —  0.05 ETH @ 2400.00 USDT"
echo "════════════════════════════════════════════════════════════"
python3 cli.py \
    --symbol ETHUSDT --side SELL --type LIMIT --quantity 0.05 --price 2400 --tif GTC \
    --dry-run --log-file logs/demo_limit.log

echo
echo "════════════════════════════════════════════════════════════"
echo "  3) STOP_MARKET SELL (bonus) — 0.002 BTC trigger @ 58000"
echo "════════════════════════════════════════════════════════════"
python3 cli.py \
    --symbol BTCUSDT --side SELL --type STOP \
    --quantity 0.002 --stop-price 58000 --price 57900 --reduce-only \
    --dry-run --log-file logs/demo_stop.log

echo
echo "════════════════════════════════════════════════════════════"
echo "  4) Validation error — quantity = -1 should be rejected"
echo "════════════════════════════════════════════════════════════"
python3 cli.py \
    --symbol BTCUSDT --side BUY --type MARKET --quantity -1 \
    --dry-run --log-file logs/demo_validation.log || true

echo
echo "Done. Inspect logs/*.log for the captured structured logs."
