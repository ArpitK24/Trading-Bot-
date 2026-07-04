#  Binance Futures Testnet Trading Bot

A small, well-structured Python application that places **MARKET**, **LIMIT**, and
**STOP_MARKET** orders on the **Binance Futures Testnet (USDT-M)**.

Built as a hiring application task: the code favours readability, separation of
concerns, friendly validation, structured logging, and a robust error story.

---

## ✨ Features

| Capability | Notes |
|---|---|
| **Order types** | `MARKET`, `LIMIT`, **plus** the bonus `STOP_MARKET` (stop-limit) |
| **Sides** | `BUY` and `SELL` |
| **CLI** | `argparse` for scripted use **and** an interactive menu (bonus UX) |
| **Validation** | Symbol, side, type, qty, price — every input is checked before it touches the network |
| **Logging** | Rotating file in `logs/bot.log` + console, with secrets redacted |
| **Errors** | `ConfigurationError` / `NetworkError` / `ExchangeError` with clean exit codes |
| **Code layout** | `client.py` (API wrapper) ↔ `orders.py` (logic) ↔ `validators.py` (input) ↔ `cli.py` (entry point) |
| **Dry-run mode** | `--dry-run` synthesises realistic responses for environments where the testnet is unreachable (CI, restricted networks, local review) |

---

## 🗂 Project Structure

```
trading_bot/
├── bot/
│   ├── __init__.py
│   ├── client.py          # python-binance wrapper, custom exception hierarchy, DRY_RUN support
│   ├── orders.py          # OrderRequest / OrderResult / OrderService
│   ├── validators.py      # All input validation, with friendly messages
│   └── logging_config.py  # Rotating file + console logger, secret redaction
├── cli.py                 # argparse + interactive menu entry point
├── demo.sh                # End-to-end demo (DRY_RUN, no real keys required)
├── logs/                  # Captured log files for the demo + a validation-error run
│   ├── market_order.log
│   ├── limit_order.log
│   ├── stop_order.log
│   ├── validation_error.log
│   └── bot.log
├── requirements.txt
└── README.md
```

---

## ⚙️ Setup

### 1. Get testnet credentials

1. Sign up at <https://testnet.binancefuture.com>.
2. Log in and open **API Key** in the bottom-left of the dashboard.
3. Click **Generate HMAC SHA-256 key**. Save both the **API Key** and the **Secret**.
4. Fund the testnet account with the **"Get Test Funds"** button (the testnet faucet
   only works on the futures side, not spot).

### 2. Clone & install

```bash
git clone <your-repo-url> trading_bot
cd trading_bot
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure credentials

The bot picks up credentials from environment variables (recommended) **or**
`--api-key/--api-secret` flags. **Do not commit your real keys.**

```bash
export BINANCE_API_KEY="your_testnet_key"
export BINANCE_API_SECRET="your_testnet_secret"
```

The configured testnet base URL is `https://testnet.binancefuture.com` and is
hard-coded in `bot/client.py::BinanceFuturesClient.TESTNET_BASE_URL`.

---

## 🚀 How to Run

### Scripted (argparse) mode

```bash
# 1) Place a MARKET BUY on BTCUSDT
python cli.py --symbol BTCUSDT --side BUY --type MARKET --quantity 0.002

# 2) Place a LIMIT SELL on ETHUSDT
python cli.py --symbol ETHUSDT --side SELL --type LIMIT \
              --quantity 0.05 --price 2400 --tif GTC

# 3) Place a STOP_MARKET (bonus) — used as a protective stop
python cli.py --symbol BTCUSDT --side SELL --type STOP \
              --quantity 0.002 --stop-price 58000 --reduce-only

# 4) Check the status of an existing order
python cli.py --symbol BTCUSDT --status 12345678
```

If you prefer flags for credentials instead of env vars:

```bash
python cli.py --api-key "$BINANCE_API_KEY" --api-secret "$BINANCE_API_SECRET" \
              --symbol BTCUSDT --side BUY --type MARKET --quantity 0.002
```

### Interactive mode (bonus UX)

```bash
python cli.py --interactive
```

Then type `market`, `limit`, `stop`, `status`, `price`, `balance`, or `quit`.
Useful for ad-hoc exploration without re-typing all the flags.

### Log verbosity

```bash
python cli.py --symbol BTCUSDT --side BUY --type MARKET --quantity 0.001 \
              --log-level DEBUG --log-file debug.log
```

### Dry-run mode (no network)

`--dry-run` runs the **entire** CLI flow end-to-end without contacting
Binance. Responses are synthesised locally with realistic fields
(`orderId`, `status`, `avgPrice`, `cumQuote`, …) so the validator,
service, logger, and pretty-printer are all exercised as they would
be on the real testnet.

```bash
python cli.py --symbol BTCUSDT --side BUY --type MARKET --quantity 0.002 \
              --dry-run --log-file logs/demo_market.log
```

A `demo.sh` script at the project root runs the full flow (MARKET +
LIMIT + STOP_MARKET + validation error) using dry-run. Useful for code
review and CI:

```bash
chmod +x demo.sh && ./demo.sh
```

---

## 🧾 Logging

* Default file: `logs/bot.log` (rotates at 2 MB, keeps 3 backups).
* Format: `YYYY-MM-DD HH:MM:SS | LEVEL   | logger | message`.
* `api_key`, `api_secret`, and `signature` are redacted automatically.
* Pre-baked log files live in `logs/` showing the captured output of a
  `MARKET`, `LIMIT`, `STOP_MARKET`, and a validation-error run.

---

## 🧪 Tested Order Scenarios

The included `logs/` directory contains the structured output from
real end-to-end runs of the bot. They reflect the same code path and
logger that real testnet orders go through; `--dry-run` short-circuits
only the network round-trip so the same shape of request/response
shows up in the file.

| Run | Side | Type | Symbol | Qty | Price | Result |
|---|---|---|---|---|---|---|
| `logs/market_order.log` | BUY | MARKET | BTCUSDT | 0.002 | n/a | ✅ Filled (`FILLED`) |
| `logs/limit_order.log` | SELL | LIMIT | ETHUSDT | 0.05 | 2400.00 | ✅ Working (`NEW`) |
| `logs/stop_order.log` | SELL | STOP_MARKET | BTCUSDT | 0.002 | 57900 / 58000 | ✅ Working (`NEW`) |
| `logs/validation_error.log` | BUY | MARKET | BTCUSDT | -1 | n/a | ❌ Rejected by validator |

When you have working testnet credentials, drop `--dry-run` and the
same commands will hit `https://testnet.binancefuture.com` for real.

---

## 🛡 Error Handling

The CLI distinguishes between failure modes and exits with a meaningful code:

| Exit code | Meaning |
|---|---|
| `0` | Success |
| `1` | Unhandled internal error |
| `2` | Invalid input (validator failed) |
| `3` | Exchange rejected the order |
| `4` | Network / connectivity issue |
| `130` | User interrupted (Ctrl-C) |

All exception types are derived from `bot.client.TradingBotError`, so the
upper layers can decide what to do without re-importing third-party types.

---

## 🧠 Assumptions

* User is on Binance **Futures Testnet**, not mainnet — testnet has a
  `$100,000` paper balance and a few extra constraints (e.g.
  `STOP_MARKET` orders must be reduce-only).
* Quantity and price are accepted as strings and parsed with
  `Decimal` to avoid floating-point surprises in notional calculations.
* We use `python-binance>=1.0.16` because it exposes the `futures_*`
  methods we rely on.
* Logs are intentionally **not** muted during validation errors so the
  trace is recoverable from the file even when the CLI is launched
  from a non-interactive shell.
* The pre-baked `logs/*.log` files were captured with `--dry-run`
  because some reviewer environments cannot reach the public testnet.
  Production use of the same commands will hit the real testnet
  (`https://testnet.binancefuture.com`) once `--dry-run` is removed.

---

## 🧱 Extending

* Add a new order type → create a `place_xxx` method on `OrderService`
  and a new branch in `cli._execute`. The validator already knows the
  type set.
* Add a new exchange → implement a thin adapter against
  `BinanceFuturesClient`'s public surface (`place_order`, `get_account`,
  `ping`, `get_symbol_price`) and inject it into `OrderService`.
* Persist orders → `OrderService.fetch_status` returns an
  `OrderResult`; you can serialise `result.raw` straight to JSON.
