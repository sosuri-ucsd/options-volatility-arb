# Daily volatility report, 2026-10-08 (SIMULATED)

> Simulated market. These numbers show how the pipeline works, not real results.

## Scoreboard

| Metric | Value |
|---|---|
| Open positions | 2 |
| Closed trades | 48 |
| Realized P&L | $7,025 |
| Unrealized P&L | $155 |
| Win rate (closed) | 81.2% |
| Win rate, short vol / long vol | 86.0% / 40.0% |
| Avg win / avg loss | $218 / $-164 |
| Mean / median IV minus RV (all days) | 6.6% / 6.8% |
| Share of readings with IV above RV | 87.5% |
| Entry threshold today (calibrated) | 12.0% |

## Today's implied vs realized vol

![iv vs rv](charts/iv_vs_rv.png)

| Ticker | Spot | ATM IV | RV close 20d | RV Parkinson 20d | IV minus RV |
|---|---|---|---|---|---|
| SIM01 | 163.36 | 36.0% | 25.8% | 30.7% | 10.2% |
| SIM02 | 33.92 | 60.9% | 62.9% | 70.7% | -2.0% |
| SIM03 | 91.74 | 39.8% | 34.3% | 38.4% | 5.5% |
| SIM04 | 320.05 | 35.4% | 27.7% | 30.7% | 7.6% |
| SIM05 | 304.63 | 43.7% | 41.0% | 48.5% | 2.7% |
| SIM06 | 231.61 | 28.0% | 23.8% | 22.5% | 4.2% |
| SIM07 | 100.36 | 47.7% | 41.5% | 42.6% | 6.2% |
| SIM08 | 209.21 | 48.2% | 50.3% | 50.5% | -2.1% |

## Signals flagged today

None crossed the threshold.

## Open positions and Greeks

| ID | Contract | Side | Entered | Entry IV | Net delta | Gamma | Vega ($/vol pt) | Theta ($/day) | P&L |
|---|---|---|---|---|---|---|---|---|---|
| 49 | SIM06261120P00220000 | SHORT_VOL | 2026-09-29 | 33.2% | 0.0 | -1.43 | -26 | 8 | $82 |
| 50 | SIM03261120C00089000 | SHORT_VOL | 2026-10-07 | 46.9% | 0.0 | -2.99 | -12 | 6 | $73 |

Portfolio Greeks: delta 0.0 shares, gamma -4.42, vega $-38 per vol point, theta $14 per day.

## Running P&L

![pnl](charts/pnl.png)
