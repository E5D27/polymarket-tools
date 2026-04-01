# Polymarket Tools

A collection of Python scripts for trading and monitoring on [Polymarket](https://polymarket.com) — a prediction market platform.

## Scripts

### `copytrade/RN1_copytrade.py`
Copy-trade bot that mirrors trades from a target wallet in real time. Polls Polymarket's data API, detects new buys, and places proportional market orders based on a configurable sizing ruleset.

### `sports/nba_live_bet.py`
Automatically places $1 market buy orders on live NBA moneyline markets — buys the lower-priced side on each active game.

### `sports/nba_monitor.py`
Monitors live NBA games on Polymarket and prints current moneyline prices. No order placement — useful for tracking markets manually.

### `sports/soccer/find_markets.py`
Given a soccer event slug, finds the full-game 1X2 (Home/Draw/Away) YES/NO markets and prints their token IDs and condition IDs.

### `sports/soccer/find_slug.py`
Searches Polymarket events by team names and returns the matching event slug and moneyline market details.

### `tools/trades_export.py`
Exports all trades for a given wallet and market to an Excel file.

```bash
python trades_export.py --user 0xYOUR_ADDRESS --slug market-slug --out trades.xlsx
```

### `tools/trades_export_soccer.py`
Same as above but fetches all three 1X2 markets for a soccer event and exports them into separate Excel sheets.

```bash
python trades_export_soccer.py --user 0xYOUR_ADDRESS --slug event-slug --out trades.xlsx
```

## Setup

```bash
pip install -r requirements.txt
```

## Configuration

In the copytrade and betting scripts, fill in your credentials at the top of the file:

```python
PRIVATE_KEY = "0xYOUR_PRIVATE_KEY_HERE"
FUNDER_ADDRESS = "0xYOUR_FUNDER_ADDRESS_HERE"
```

> ⚠️ Never commit your real private key. Use a `.env` file or environment variables in production.

## Stack
- Python 3.10+
- [py-clob-client](https://github.com/Polymarket/py-clob-client)
- Polymarket Gamma API / Data API / CLOB API
