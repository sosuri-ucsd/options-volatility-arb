"""The ledger: every signal, entry, exit, daily mark and Greek, saved to a SQLite file.

How a simulated trade works
---------------------------
SELL_VOL (implied vol looks too high):
    Sell the option at the bid, then buy or sell shares so the position has zero delta.
    We now make money if the stock moves LESS than the option price assumed.
BUY_VOL (implied vol looks too low):
    Buy the option at the ask and hedge delta the same way. We make money if the stock
    moves MORE than the option price assumed.

Every day the hedge is reset to delta zero again (re-hedging). That is the whole point:
with delta removed, what is left is a bet on volatility itself, not on direction.

Accounting is plain cash accounting. Each position starts with zero cash. Selling adds
cash, buying spends it. Value = cash + option market value + hedge market value, and since
we started at zero, value IS the profit or loss.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS vol_history (
    date TEXT, ticker TEXT, spot REAL, rv_close REAL, rv_parkinson REAL, atm_iv REAL, spread REAL,
    PRIMARY KEY (date, ticker));
CREATE TABLE IF NOT EXISTS signals (
    date TEXT, ticker TEXT, contract TEXT, kind TEXT, strike REAL, expiry TEXT, dte INTEGER,
    spot REAL, iv REAL, rv REAL, spread REAL, threshold REAL, signal TEXT, acted INTEGER);
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT, contract TEXT, kind TEXT, strike REAL,
    expiry TEXT, side TEXT, qty INTEGER, entry_date TEXT, entry_price REAL, entry_spot REAL,
    entry_iv REAL, entry_rv REAL, hedge_shares REAL, cash REAL, status TEXT,
    exit_date TEXT, exit_price REAL, exit_reason TEXT, pnl REAL, days_held INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS marks (
    date TEXT, position_id INTEGER, spot REAL, option_mid REAL, iv REAL, rv REAL,
    delta REAL, gamma REAL, vega REAL, theta REAL, hedge_shares REAL, cash REAL, pnl REAL,
    PRIMARY KEY (date, position_id));
"""


class Ledger:
    def __init__(self, path: str, multiplier: int = 100, hedge_cost_bps: float = 1.0):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.mult = multiplier
        self.cost = hedge_cost_bps / 1e4

    # ---------------- logging -------------------------------------------
    def log_vol(self, date: dt.date, ticker: str, spot: float, rv_c: float, rv_p: float, atm_iv: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO vol_history VALUES (?,?,?,?,?,?,?)",
                        (str(date), ticker, spot, rv_c, rv_p, atm_iv, atm_iv - rv_c))
        self.db.commit()

    def spread_history(self) -> pd.Series:
        return pd.read_sql("SELECT spread FROM vol_history", self.db)["spread"]

    def log_signals(self, date: dt.date, flagged: pd.DataFrame, threshold: float, acted_contract: str | None) -> None:
        for r in flagged.itertuples(index=False):
            self.db.execute("INSERT INTO signals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (str(date), r.ticker, r.contract, r.kind, r.strike, str(r.expiry), int(r.dte),
                             r.spot, r.iv, r.rv, r.spread, threshold, r.signal,
                             int(r.contract == acted_contract)))
        self.db.commit()

    # ---------------- positions -----------------------------------------
    def open_positions(self) -> pd.DataFrame:
        return pd.read_sql("SELECT * FROM positions WHERE status='OPEN'", self.db)

    def open_position(self, date: dt.date, row, qty_contracts: int, rv: float) -> int:
        """Enter a delta hedged option position. `row` is one screened contract."""
        if row.signal == "SELL_VOL":
            side, qty, price = "SHORT_VOL", -qty_contracts, row.bid
        else:
            side, qty, price = "LONG_VOL", qty_contracts, row.ask
        cash = -qty * self.mult * price                       # selling (qty<0) brings cash in
        hedge = -qty * self.mult * row.delta                  # shares that cancel the option's delta
        cash -= hedge * row.spot + abs(hedge) * row.spot * self.cost
        cur = self.db.execute(
            "INSERT INTO positions (ticker, contract, kind, strike, expiry, side, qty, entry_date, entry_price,"
            " entry_spot, entry_iv, entry_rv, hedge_shares, cash, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'OPEN')",
            (row.ticker, row.contract, row.kind, row.strike, str(row.expiry), side, qty, str(date), price,
             row.spot, row.iv, rv, hedge, cash))
        self.db.commit()
        return cur.lastrowid

    def mark(self, date: dt.date, pos: pd.Series, spot: float, mid: float, iv: float, rv: float, greeks: dict) -> float:
        """Mark one position to market and re-hedge it back to zero delta. Returns P&L to date."""
        new_hedge = -pos.qty * self.mult * greeks["delta"]
        trade = new_hedge - pos.hedge_shares
        cash = pos.cash - trade * spot - abs(trade) * spot * self.cost
        pnl = cash + pos.qty * self.mult * mid + new_hedge * spot
        self.db.execute("UPDATE positions SET hedge_shares=?, cash=?, pnl=?, days_held=days_held+1 WHERE id=?",
                        (new_hedge, cash, pnl, int(pos.id)))
        # Position level Greeks: one option's Greek times contracts times 100.
        scale = pos.qty * self.mult
        self.db.execute("INSERT OR REPLACE INTO marks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (str(date), int(pos.id), spot, mid, iv, rv, scale * greeks["delta"] + new_hedge,
                         scale * greeks["gamma"], scale * greeks["vega"], scale * greeks["theta"],
                         new_hedge, cash, pnl))
        self.db.commit()
        return pnl

    def close(self, date: dt.date, pos_id: int, spot: float, exit_price: float, reason: str) -> float:
        """Close the option at `exit_price` and unwind the stock hedge at `spot`."""
        pos = pd.read_sql("SELECT * FROM positions WHERE id=?", self.db, params=(pos_id,)).iloc[0]
        cash = pos.cash + pos.qty * self.mult * exit_price     # buying back a short costs cash
        cash += pos.hedge_shares * spot - abs(pos.hedge_shares) * spot * self.cost
        self.db.execute("UPDATE positions SET status='CLOSED', exit_date=?, exit_price=?, exit_reason=?, pnl=?,"
                        " hedge_shares=0, cash=? WHERE id=?",
                        (str(date), exit_price, reason, cash, cash, pos_id))
        self.db.commit()
        return cash

    # ---------------- summaries -----------------------------------------
    def table(self, name: str) -> pd.DataFrame:
        return pd.read_sql(f"SELECT * FROM {name}", self.db)

    def daily_pnl(self) -> pd.Series:
        """Total P&L (open marks plus closed trades) for every date in the ledger."""
        marks = self.table("marks")
        pos = self.table("positions")
        if marks.empty and pos.empty:
            return pd.Series(dtype=float)
        dates = sorted(set(marks["date"]) | set(pos["exit_date"].dropna()))
        out = {}
        for d in dates:
            closed = pos[(pos.status == "CLOSED") & (pos.exit_date <= d)]["pnl"].sum()
            open_ids = pos[(pos.entry_date <= d) & ((pos.exit_date.isna()) | (pos.exit_date > d))]["id"]
            m = marks[(marks.date == d) & (marks.position_id.isin(open_ids))]["pnl"].sum()
            out[d] = closed + m
        return pd.Series(out).sort_index()

    def stats(self) -> dict:
        pos = self.table("positions")
        closed = pos[pos.status == "CLOSED"]
        vh = self.table("vol_history")
        return {
            "open_positions": int((pos.status == "OPEN").sum()),
            "closed_trades": int(len(closed)),
            "realized_pnl": float(closed["pnl"].sum()) if len(closed) else 0.0,
            "unrealized_pnl": float(pos[pos.status == "OPEN"]["pnl"].fillna(0).sum()),
            "win_rate": float((closed["pnl"] > 0).mean()) if len(closed) else float("nan"),
            "avg_win": float(closed.loc[closed.pnl > 0, "pnl"].mean()) if (closed.pnl > 0).any() else float("nan"),
            "avg_loss": float(closed.loc[closed.pnl <= 0, "pnl"].mean()) if (closed.pnl <= 0).any() else float("nan"),
            "short_vol_win_rate": _wr(closed, "SHORT_VOL"),
            "long_vol_win_rate": _wr(closed, "LONG_VOL"),
            "mean_spread": float(vh["spread"].mean()) if len(vh) else float("nan"),
            "median_spread": float(vh["spread"].median()) if len(vh) else float("nan"),
            "pct_iv_above_rv": float((vh["spread"] > 0).mean()) if len(vh) else float("nan"),
        }


def _wr(closed: pd.DataFrame, side: str) -> float:
    s = closed[closed.side == side]
    return float((s["pnl"] > 0).mean()) if len(s) else float("nan")
