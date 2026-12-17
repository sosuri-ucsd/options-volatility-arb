"""Entry point.

    python main.py run              one live daily cycle on Yahoo Finance data
    python main.py demo --days 200  replay the full pipeline on a simulated market

One daily cycle does four things, in this order:
  1. Re-price every open position, re-hedge its delta, and close it if an exit rule fires.
  2. For each ticker: compute realized vol, pull the options chain, solve implied vol.
  3. Compare IV with RV, log the readings, flag contracts past the calibrated threshold,
     and open a simulated delta hedged position on the strongest signal.
  4. Write the daily report and CSV ledger.
"""
from __future__ import annotations

import argparse
import datetime as dt

import numpy as np
import pandas as pd

import config as C
from data_feed import SimulatedFeed, filter_chain
from position_tracker import Ledger
from reporter import write_report
from vol_engine import (add_iv_and_greeks, bs_greeks, calibrate_threshold, implied_vol,
                        realized_vol_close, realized_vol_parkinson, screen)


def _quote_for(feed, pos) -> tuple[float, float, float, float] | None:
    """Current bid, ask, mid and spot for a contract we hold."""
    expiry = dt.date.fromisoformat(pos.expiry)
    ch = feed.chain(pos.ticker, 0, 10_000, only_expiry=expiry)
    row = ch[ch.contract == pos.contract]
    if row.empty:
        return None
    r = row.iloc[0]
    return float(r.bid), float(r.ask), float(r.mid), float(r.spot)


def manage_open_positions(feed, ledger: Ledger, today: dt.date, rv_today: dict) -> None:
    for pos in ledger.open_positions().itertuples(index=False):
        expiry = dt.date.fromisoformat(pos.expiry)
        dte = (expiry - today).days
        q = _quote_for(feed, pos)
        if q is None:
            # Contract vanished from the feed (expired or delisted): settle at intrinsic value.
            spot = feed.spot(pos.ticker)
            intrinsic = max(spot - pos.strike, 0) if pos.kind == "call" else max(pos.strike - spot, 0)
            ledger.close(today, pos.id, spot, intrinsic, "no_quote_settled_intrinsic")
            continue
        bid, ask, mid, spot = q
        T = max(dte, 0) / 365.0
        iv = implied_vol(mid, spot, pos.strike, T, C.RISK_FREE_RATE, pos.kind)
        if not np.isfinite(iv):
            iv = pos.entry_iv
        rv = rv_today.get(pos.ticker, pos.entry_rv)
        spread_now = iv - rv
        entry_spread = pos.entry_iv - pos.entry_rv

        reason = None
        if dte <= C.EXIT_DTE:
            reason = "near_expiry"
        elif pos.days_held >= C.MAX_HOLD_DAYS:
            reason = "max_hold"
        elif abs(spread_now) < C.EXIT_THRESHOLD or np.sign(spread_now) != np.sign(entry_spread):
            reason = "spread_reverted"

        if reason:
            exit_px = ask if pos.qty < 0 else bid   # buy back shorts at the ask, sell longs at the bid
            ledger.close(today, pos.id, spot, exit_px, reason)
        else:
            g = bs_greeks(spot, pos.strike, T, C.RISK_FREE_RATE, iv, pos.kind)
            ledger.mark(today, pd.Series(pos._asdict()), spot, mid, iv, rv, g)


def run_cycle(feed, ledger: Ledger, report_dir: str, ledger_dir: str | None, label: str) -> str:
    today = feed.today()

    # Realized vol for every ticker first; open positions need it to decide exits.
    vol_rows, chains = [], {}
    for t in C.UNIVERSE:
        try:
            h = feed.history(t, C.HISTORY_DAYS)
            if len(h) < C.RV_WINDOW + 2:
                continue
            rv_c = float(realized_vol_close(h["Close"], C.RV_WINDOW).iloc[-1])
            rv_p = float(realized_vol_parkinson(h["High"], h["Low"], C.RV_WINDOW).iloc[-1])
            spot = float(h["Close"].iloc[-1])
            raw = feed.chain(t, C.MIN_DTE, C.MAX_DTE)
            ch = filter_chain(raw, spot, C.MONEYNESS_BAND, C.MIN_OPEN_INTEREST, C.MAX_REL_SPREAD)
            print(f"{t}: spot {spot:.2f}, RV {rv_c:.1%}, {len(raw)} contracts pulled, {len(ch)} usable")
            if ch.empty:
                continue
            ch = add_iv_and_greeks(ch, spot, C.RISK_FREE_RATE)
            # ATM IV = average IV of the 4 contracts with strike closest to spot in the nearest
            # usable expiry. One clean number per ticker per day for calibration and charts.
            near = ch[ch.expiry == ch.expiry.min()].copy()
            near["dist"] = (near.strike - spot).abs()
            atm_iv = float(near.nsmallest(4, "dist")["iv"].mean())
            ledger.log_vol(today, t, spot, rv_c, rv_p, atm_iv)
            vol_rows.append({"ticker": t, "spot": spot, "atm_iv": atm_iv, "rv_close": rv_c, "rv_parkinson": rv_p})
            # Data check: a huge one day jump in closes that the intraday range doesn't
            # show (close RV far above Parkinson RV) is usually a split Yahoo hasn't
            # adjusted yet, or a bad print. Don't open new trades on numbers like that.
            jump = float(np.log(h["Close"]).diff().tail(C.RV_WINDOW).abs().max())
            if jump > C.MAX_DAILY_MOVE:
                print(f"[data check] {t}: {jump:.0%} one day move in the RV window, no new trades")
                continue
            chains[t] = (ch, rv_c)
        except Exception as e:  # one bad ticker should not kill the whole run
            print(f"[warn] {t}: {e}")

    rv_today = {r["ticker"]: r["rv_close"] for r in vol_rows}
    manage_open_positions(feed, ledger, today, rv_today)

    threshold = calibrate_threshold(ledger.spread_history(), C.DEFAULT_ENTRY_THRESHOLD,
                                    C.CALIBRATION_QUANTILE, C.CALIBRATION_MIN_OBS)
    held = set(ledger.open_positions()["ticker"])
    n_open = len(held)
    all_flagged = []
    for t, (ch, rv) in chains.items():
        s = screen(ch, rv, threshold)
        flagged = s[s.signal != "NONE"]
        acted = None
        if not flagged.empty and t not in held and n_open < C.MAX_OPEN_POSITIONS:
            best = flagged.iloc[0]
            pos_id = ledger.open_position(today, best, C.CONTRACTS_PER_TRADE, rv)
            g = {k: best[k] for k in ("delta", "gamma", "vega", "theta")}
            pos = ledger.table("positions").set_index("id").loc[pos_id]
            pos["id"] = pos_id
            ledger.mark(today, pos, best.spot, best.mid, best.iv, rv, g)
            acted, n_open = best.contract, n_open + 1
        ledger.log_signals(today, flagged, threshold, acted)
        all_flagged.append(flagged)

    flagged_df = pd.concat(all_flagged) if all_flagged else pd.DataFrame()
    if not flagged_df.empty:
        flagged_df = flagged_df.sort_values("spread", key=lambda s: s.abs(), ascending=False)
    return write_report(ledger, today, pd.DataFrame(vol_rows), threshold, flagged_df,
                        report_dir, ledger_dir, label)


def main() -> None:
    ap = argparse.ArgumentParser(description="Options volatility arbitrage screener and paper trader")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="one live daily cycle (Yahoo Finance)")
    d = sub.add_parser("demo", help="replay on a simulated market")
    d.add_argument("--days", type=int, default=200)
    d.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    if args.cmd == "run":
        from data_feed import YahooFeed
        ledger = Ledger(C.LEDGER_PATH, C.CONTRACT_MULTIPLIER, C.HEDGE_COST_BPS)
        print(run_cycle(YahooFeed(), ledger, C.REPORT_DIR, "ledger", "LIVE"))
    else:
        import os
        if os.path.exists(C.DEMO_LEDGER_PATH):
            os.remove(C.DEMO_LEDGER_PATH)
        # Made-up tickers so nobody mistakes simulated prices for real ones.
        C.UNIVERSE = [f"SIM{i:02d}" for i in range(1, 9)]
        feed = SimulatedFeed(C.UNIVERSE, n_days=args.days, seed=args.seed, r=C.RISK_FREE_RATE)
        ledger = Ledger(C.DEMO_LEDGER_PATH, C.CONTRACT_MULTIPLIER, C.HEDGE_COST_BPS)
        text = ""
        for i in range(C.HISTORY_DAYS // 4, args.days):
            feed.set_day(i)
            text = run_cycle(feed, ledger, C.DEMO_REPORT_DIR, "demo_output/ledger_csv", "SIMULATED")
        print(text)


if __name__ == "__main__":
    main()
