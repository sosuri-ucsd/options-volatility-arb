"""Daily report: a Markdown summary, two charts, and CSV copies of the ledger tables."""
from __future__ import annotations

import datetime as dt
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from position_tracker import Ledger  # noqa: E402


def _fmt(x, pct=False, money=False):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "n/a"
    if pct:
        return f"{x * 100:.1f}%"
    if money:
        return f"${x:,.0f}"
    return f"{x:.3f}"


def write_report(ledger: Ledger, date: dt.date, todays_vol: pd.DataFrame, threshold: float,
                 todays_signals: pd.DataFrame, out_dir: str, ledger_dir: str | None = None,
                 label: str = "LIVE") -> str:
    os.makedirs(os.path.join(out_dir, "charts"), exist_ok=True)
    st = ledger.stats()
    pnl = ledger.daily_pnl()
    pos = ledger.table("positions")
    open_pos = pos[pos.status == "OPEN"]
    marks = ledger.table("marks")
    today_marks = marks[marks.date == str(date)]

    # --- chart 1: today's implied vs realized vol per ticker ----------------
    if not todays_vol.empty:
        fig, ax = plt.subplots(figsize=(9, 4))
        x = range(len(todays_vol))
        ax.bar([i - 0.2 for i in x], todays_vol["atm_iv"] * 100, 0.4, label="Implied vol (ATM)")
        ax.bar([i + 0.2 for i in x], todays_vol["rv_close"] * 100, 0.4, label="Realized vol (20d)")
        ax.set_xticks(list(x))
        ax.set_xticklabels(todays_vol["ticker"])
        ax.set_ylabel("Annualized vol, %")
        ax.set_title(f"Implied vs realized volatility, {date}")
        ax.legend()
        fig.tight_layout()
        fig.savefig(os.path.join(out_dir, "charts", "iv_vs_rv.png"), dpi=110)
        plt.close(fig)

    # --- chart 2: running P&L -------------------------------------------------
    if len(pnl):
        fig, ax = plt.subplots(figsize=(9, 3.5))
        ax.plot(pd.to_datetime(pnl.index), pnl.values)
        ax.axhline(0, color="grey", lw=0.8)
        ax.set_ylabel("Total P&L, $")
        ax.set_title("Running P&L of simulated positions")
        fig.autofmt_xdate()
        fig.tight_layout()
        fig.savefig(os.path.join(out_dir, "charts", "pnl.png"), dpi=110)
        plt.close(fig)

    # --- markdown -------------------------------------------------------------
    L = [f"# Daily volatility report, {date} ({label})", ""]
    if label != "LIVE":
        L += ["> Simulated market. These numbers show how the pipeline works, not real results.", ""]
    L += ["## Scoreboard", "",
          "| Metric | Value |", "|---|---|",
          f"| Open positions | {st['open_positions']} |",
          f"| Closed trades | {st['closed_trades']} |",
          f"| Realized P&L | {_fmt(st['realized_pnl'], money=True)} |",
          f"| Unrealized P&L | {_fmt(st['unrealized_pnl'], money=True)} |",
          f"| Win rate (closed) | {_fmt(st['win_rate'], pct=True)} |",
          f"| Win rate, short vol / long vol | {_fmt(st['short_vol_win_rate'], pct=True)} / "
          f"{_fmt(st['long_vol_win_rate'], pct=True)} |",
          f"| Avg win / avg loss | {_fmt(st['avg_win'], money=True)} / {_fmt(st['avg_loss'], money=True)} |",
          f"| Mean / median IV minus RV (all days) | {_fmt(st['mean_spread'], pct=True)} / "
          f"{_fmt(st['median_spread'], pct=True)} |",
          f"| Share of readings with IV above RV | {_fmt(st['pct_iv_above_rv'], pct=True)} |",
          f"| Entry threshold today (calibrated) | {_fmt(threshold, pct=True)} |", ""]

    L += ["## Today's implied vs realized vol", "", "![iv vs rv](charts/iv_vs_rv.png)", "",
          "| Ticker | Spot | ATM IV | RV close 20d | RV Parkinson 20d | IV minus RV |", "|---|---|---|---|---|---|"]
    for r in todays_vol.itertuples(index=False):
        L.append(f"| {r.ticker} | {r.spot:.2f} | {_fmt(r.atm_iv, pct=True)} | {_fmt(r.rv_close, pct=True)} | "
                 f"{_fmt(r.rv_parkinson, pct=True)} | {_fmt(r.atm_iv - r.rv_close, pct=True)} |")
    L.append("")

    L += ["## Signals flagged today", ""]
    if todays_signals.empty:
        L.append("None crossed the threshold.")
    else:
        L += ["| Ticker | Contract | Type | Strike | DTE | IV | RV | Spread | Signal |", "|---|---|---|---|---|---|---|---|---|"]
        for r in todays_signals.head(25).itertuples(index=False):
            L.append(f"| {r.ticker} | {r.contract} | {r.kind} | {r.strike:g} | {r.dte} | {_fmt(r.iv, pct=True)} | "
                     f"{_fmt(r.rv, pct=True)} | {_fmt(r.spread, pct=True)} | {r.signal} |")
    L.append("")

    L += ["## Open positions and Greeks", ""]
    if open_pos.empty:
        L.append("No open positions.")
    else:
        g = today_marks.set_index("position_id")
        L += ["| ID | Contract | Side | Entered | Entry IV | Net delta | Gamma | Vega ($/vol pt) | Theta ($/day) | P&L |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for p in open_pos.itertuples(index=False):
            m = g.loc[p.id] if p.id in g.index else None
            vals = [f"{m.delta:.1f}", f"{m.gamma:.2f}", f"{m.vega:.0f}", f"{m.theta:.0f}"] if m is not None \
                else ["new"] * 4
            L.append(f"| {p.id} | {p.contract} | {p.side} | {p.entry_date} | {_fmt(p.entry_iv, pct=True)} | "
                     + " | ".join(vals) + f" | {_fmt(p.pnl, money=True)} |")
        if not today_marks.empty:
            tot = today_marks[today_marks.position_id.isin(open_pos.id)][["delta", "gamma", "vega", "theta"]].sum()
            L += ["", f"Portfolio Greeks: delta {tot.delta:.1f} shares, gamma {tot.gamma:.2f}, "
                      f"vega ${tot.vega:,.0f} per vol point, theta ${tot.theta:,.0f} per day."]
    L.append("")

    if len(pnl):
        L += ["## Running P&L", "", "![pnl](charts/pnl.png)", ""]

    closed_today = pos[(pos.status == "CLOSED") & (pos.exit_date == str(date))]
    if not closed_today.empty:
        L += ["## Closed today", "", "| ID | Contract | Side | Reason | P&L |", "|---|---|---|---|---|"]
        for p in closed_today.itertuples(index=False):
            L.append(f"| {p.id} | {p.contract} | {p.side} | {p.exit_reason} | {_fmt(p.pnl, money=True)} |")
        L.append("")

    text = "\n".join(L)
    with open(os.path.join(out_dir, "latest.md"), "w") as f:
        f.write(text)

    # CSV copies so the ledger can be read right on GitHub.
    if ledger_dir:
        os.makedirs(ledger_dir, exist_ok=True)
        for t in ("positions", "signals", "vol_history"):
            ledger.table(t).to_csv(os.path.join(ledger_dir, f"{t}.csv"), index=False)
        pnl.rename("total_pnl").to_csv(os.path.join(ledger_dir, "daily_pnl.csv"), index_label="date")
    return text
