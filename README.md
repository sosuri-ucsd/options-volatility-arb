# Options Volatility Arbitrage System

A live options screening and paper trading system built in Python. Pulls equity options chains via REST APIs, computes rolling realized volatility from historical price data, and flags contracts where implied volatility diverges from realized volatility beyond a calibrated threshold.

## How It Works

1. **Data Collection** — Fetches live options chains and underlying price history via REST APIs
2. **Volatility Estimation** — Computes rolling realized volatility from historical returns; extracts implied volatility from options prices
3. **Signal Generation** — Flags contracts where implied vol exceeds realized vol beyond a threshold, indicating potentially overpriced options
4. **Position Management** — Tracks Greeks (delta, vega, theta) on open simulated positions; adjusts exposure as market conditions change
5. **Logging & Reporting** — Logs all signals, entries, exits, and P&L to evaluate edge consistency over time; generates daily summary reports

## Status

Active development. Core data pipeline and screener complete; position tracking and reporting in progress.

## Tech Stack

- Python
- REST APIs (options chain and price data)
- NumPy, SciPy, Pandas, Matplotlib

## Setup

```
pip install numpy scipy pandas matplotlib requests
```

Add your data provider API key to config.py before running.

## Disclaimer

For research and educational purposes only. All positions are simulated — no real money is traded.
