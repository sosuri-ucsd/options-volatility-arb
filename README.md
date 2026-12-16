# Options Volatility Arbitrage System

A daily screener and paper trader that compares what options **expect** a stock to do
(implied volatility) with what the stock **actually did** (realized volatility). When the
two disagree by more than a calibrated threshold, it opens a simulated, delta hedged
option position, tracks its Greeks every day, and logs every signal, trade and dollar of
P&L so we can see whether the gap is a real, repeatable edge.

No real money is traded. All positions are simulated.

## Explain it to a non-quant (30 seconds)

An option is like an insurance policy on a stock. Its price depends mostly on one thing
nobody knows for sure: how much the stock will bounce around before the policy expires.
The bounce the market is *charging for* is called **implied volatility**. The bounce the
stock has *actually shown* lately is called **realized volatility**.

Most of the time insurance is priced a little high, because sellers want to be paid for
taking risk. Sometimes it gets priced much too high (people panic) or too low (a calm
market is about to wake up). This system checks a dozen big stocks every day, measures
both numbers, and flags the options where the gap is unusually wide. Then it pretends to
sell the overpriced insurance (or buy the underpriced kind) and removes the bet on which
direction the stock goes, so the only thing left is the bet on *how much* it moves. It
keeps score every day to find out whether that bet actually pays.

## How it works

```mermaid
flowchart LR
    A[Price history<br/>Yahoo REST] --> B[Realized vol<br/>20 day close to close<br/>and Parkinson]
    C[Options chains<br/>Yahoo REST] --> D[Filter: near the money,<br/>14 to 60 days, liquid]
    D --> E[Solve implied vol<br/>Black-Scholes + Brent]
    B --> F{IV minus RV<br/>past threshold?}
    E --> F
    G[(Past spreads)] --> H[Calibrated threshold<br/>80th percentile]
    H --> F
    F -- yes --> I[Open simulated position<br/>sell or buy option,<br/>hedge delta with stock]
    I --> J[Every day: re-price,<br/>Greeks, re-hedge, exit rules]
    J --> K[(SQLite ledger<br/>signals, trades, marks)]
    K --> L[Daily report<br/>P&L, win rate, spread stats]
```

1. **Realized vol.** Pull about 120 days of daily prices. Take daily log returns, measure
   their standard deviation over the last 20 days, and scale by √252 to make it yearly.
   A second estimate (Parkinson) uses each day's high and low, which captures intraday
   swings the closing price hides.
2. **Options chains.** Pull calls and puts for up to three expiries between 14 and 60 days
   out. Keep strikes within 5% of the stock price, with at least 100 contracts of open
   interest and a bid/ask gap under 10% of the price. Everything else is too noisy.
3. **Implied vol.** For each contract, find the volatility that makes the Black-Scholes
   price equal the bid/ask midpoint, using Brent's root finder. We compute this ourselves
   rather than trusting the vendor's number.
4. **Signal.** `spread = IV − RV`. If the spread is above the threshold the option looks
   expensive (**SELL_VOL**). If it is below minus the threshold it looks cheap (**BUY_VOL**).
5. **Calibrated threshold.** Implied vol is normally a few points above realized vol (the
   *volatility risk premium*). So a fixed small threshold would flag almost everything. The
   threshold is the 80th percentile of every |IV − RV| reading logged so far, so only the
   most extreme fifth counts. Until 30 readings exist it uses 6 vol points.
6. **Position.** Take the strongest signal per stock (one position per stock, ten total).
   Sell at the bid or buy at the ask, then buy or sell 100 × delta shares so the position
   does not care which way the stock moves.
7. **Daily management.** Re-price the option, recompute delta, gamma, vega and theta,
   trade shares to get back to zero delta, and log it all. Close when the spread shrinks
   below 2 vol points or flips sign, after 20 trading days, or when 5 days are left to expiry.
8. **Report.** `reports/latest.md` shows the scoreboard (P&L, win rate split by short vol
   and long vol, average win and loss, spread statistics), today's IV vs RV per stock,
   flagged signals, open positions with their Greeks, and the P&L chart. The CSV files in
   `ledger/` hold the full history.

## The ideas behind it

| Idea | Plain English |
|---|---|
| Implied volatility | The amount of movement the option price assumes. Higher IV means a pricier option. |
| Realized volatility | How much the stock actually moved recently, as a yearly percentage. |
| Volatility risk premium | IV is usually above RV, because option sellers want to be paid for tail risk. |
| Delta | How much the option's price changes when the stock moves $1. We cancel it with shares. |
| Gamma | How fast delta changes. Short options have negative gamma: big moves hurt you. |
| Vega | Dollars gained or lost when implied vol moves 1 point. Short vol positions have negative vega. |
| Theta | Dollars the option loses each day from time passing. Short options collect it. |
| Delta hedging | Holding shares against the option so a small stock move nets to zero. What is left is a bet on volatility. |

**Why delta hedged short vol makes money when IV > RV.** Each day a short option collects
theta (time decay) and loses on gamma (the stock moved and the hedge lagged). Black-Scholes
sets those two to cancel exactly when the stock moves at the implied vol. If the stock
actually moves less, theta wins. Roughly, daily P&L ≈ ½ · Γ · S² · (σ²implied − σ²realized) · dt.

## Repository layout

| File | Job |
|---|---|
| `config.py` | Universe, windows, thresholds, position rules |
| `data_feed.py` | `YahooFeed` (live REST data) and `SimulatedFeed` (reproducible fake market) |
| `vol_engine.py` | Realized vol, Black-Scholes, Greeks, implied vol solver, screener, threshold calibration |
| `position_tracker.py` | SQLite ledger: signals, entries, daily marks with Greeks, exits, P&L |
| `reporter.py` | Daily Markdown report, charts, CSV export |
| `main.py` | Runs one daily cycle (`run`) or a simulated replay (`demo`) |
| `tests/` | Put-call parity, IV round trip, Greeks vs finite differences, RV accuracy, end to end run |
| `.github/workflows/daily.yml` | Runs `python main.py run` every weekday during market hours and commits the ledger and report |

## Run it

```bash
pip install -r requirements.txt
python main.py run            # one live cycle on today's market (needs internet)
python main.py demo           # full replay on a simulated market, no internet needed
python -m pytest -q           # tests
```

Live output goes to `reports/latest.md` and `ledger/`. Demo output goes to `demo_output/`.

## Results so far

The live ledger starts from the first scheduled run and grows every trading day; see
`reports/latest.md`. The `demo_output/` folder shows a 200 day replay on a **simulated**
market, built so that implied vol carries a premium over realized vol like real markets
do. It exists to prove the plumbing works end to end; its P&L is not evidence of an edge.

## Honest limitations

* Black-Scholes assumes constant vol and European exercise. US single stock options are
  American, so deep in the money puts are slightly mispriced by this model.
* Comparing implied vol (forward looking) with trailing 20 day realized vol is a rough
  forecast. A better one would forecast RV with GARCH or HAR and compare against that.
* Free quotes can be delayed and bid/ask can be empty outside market hours, which is why
  the scheduled run happens mid session.
* Fills are assumed at the quoted bid or ask with no market impact, and the hedge pays
  1 basis point per trade.
