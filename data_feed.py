"""Market data in, clean DataFrames out.

Two feeds share one interface, so the rest of the system never knows which it is using:

* YahooFeed      live data. Price history and full options chains from Yahoo Finance's
                 REST endpoints (through the free `yfinance` library). No API key needed.
* SimulatedFeed  a fake but realistic market, generated from a fixed random seed. Used by
                 `python main.py demo` and by the tests, so the whole pipeline can run
                 anywhere, even with no internet.

Every chain comes back with the same columns:
    contract, ticker, kind ('call'/'put'), strike, expiry (date), dte, T (years),
    bid, ask, mid, volume, open_interest, spot
"""
from __future__ import annotations

import datetime as dt
import math
import zlib

import numpy as np
import pandas as pd

from vol_engine import bs_price

CHAIN_COLUMNS = ["contract", "ticker", "kind", "strike", "expiry", "dte", "T",
                 "bid", "ask", "mid", "volume", "open_interest", "spot"]


class YahooFeed:
    """Live data from Yahoo Finance."""

    def __init__(self):
        import yfinance as yf  # imported here so demo mode works without it
        self.yf = yf
        self._cache: dict = {}

    def today(self) -> dt.date:
        # Trading date in New York, not the server's clock (GitHub runners use UTC).
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York")).date()

    def history(self, ticker: str, days: int) -> pd.DataFrame:
        df = self.yf.Ticker(ticker).history(period=f"{int(days * 1.6)}d", auto_adjust=True)
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        # Yahoo sometimes adds a row with no prices (a day that hasn't traded yet, or a
        # half-filled bar). One empty last row turns the spot price and realized vol into
        # NaN, so drop such rows before using the data.
        df = df[["Open", "High", "Low", "Close"]].dropna(subset=["Close"])
        df = df[~df.index.duplicated(keep="last")]
        return df.tail(days)

    def spot(self, ticker: str) -> float:
        return float(self.history(ticker, 5)["Close"].iloc[-1])

    def chain(self, ticker: str, min_dte: int, max_dte: int, max_expiries: int = 3,
              only_expiry: dt.date | None = None) -> pd.DataFrame:
        """Options chain for expiries between min_dte and max_dte days away.

        Big names like SPY list an expiry almost every day, so we keep at most
        `max_expiries` of them, spread evenly across the window. `only_expiry` pulls a
        single expiry instead (used to re-price a position we already hold).
        """
        key = (ticker, min_dte, max_dte, max_expiries, only_expiry)
        if key in self._cache:
            return self._cache[key]
        tk = self.yf.Ticker(ticker)
        spot = self.spot(ticker)
        today = self.today()
        if only_expiry is not None:
            expiries = [only_expiry]
        else:
            expiries = [dt.date.fromisoformat(e) for e in tk.options]
            expiries = [e for e in expiries if min_dte <= (e - today).days <= max_dte]
            if len(expiries) > max_expiries:
                idx = np.linspace(0, len(expiries) - 1, max_expiries).round().astype(int)
                expiries = [expiries[i] for i in sorted(set(idx))]
        frames = []
        for expiry in expiries:
            dte = (expiry - today).days
            oc = tk.option_chain(expiry.isoformat())
            for kind, df in (("call", oc.calls), ("put", oc.puts)):
                f = pd.DataFrame({
                    "contract": df["contractSymbol"],
                    "kind": kind,
                    "strike": df["strike"].astype(float),
                    "bid": df["bid"].fillna(0.0).astype(float),
                    "ask": df["ask"].fillna(0.0).astype(float),
                    "last": df["lastPrice"].fillna(0.0).astype(float),
                    "volume": df["volume"].fillna(0).astype(int),
                    "open_interest": df["openInterest"].fillna(0).astype(int),
                })
                f["expiry"], f["dte"] = expiry, dte
                frames.append(f)
        if not frames:
            return pd.DataFrame(columns=CHAIN_COLUMNS)
        out = pd.concat(frames, ignore_index=True)
        # Use the bid/ask midpoint. If the book is empty (common after hours) fall back to
        # the last traded price so open positions can still be marked.
        has_book = (out["bid"] > 0) & (out["ask"] > 0)
        out["mid"] = np.where(has_book, (out["bid"] + out["ask"]) / 2, out["last"])
        out["ticker"], out["spot"] = ticker, spot
        out["T"] = out["dte"] / 365.0
        self._cache[key] = out[CHAIN_COLUMNS]
        return self._cache[key]


class SimulatedFeed:
    """A reproducible fake market for demos and tests.

    How the fake world works:
      * Each stock's true volatility drifts around a long-run level and sometimes jumps.
      * Prices follow a random walk using that true volatility.
      * Option traders do not see true vol. They quote implied vol from a slow moving
        estimate of recent vol, plus an insurance premium, plus noise. So implied vol
        is usually a bit too high, and after a sudden vol jump it is briefly too low.
        That is the same pattern seen in real markets, which gives the screener
        something to find.
    """

    def __init__(self, tickers: list[str], n_days: int = 260, seed: int = 7,
                 start: dt.date = dt.date(2026, 1, 2), r: float = 0.04):
        rng = np.random.default_rng(seed)
        self.tickers, self.r = tickers, r
        self.dates = pd.bdate_range(start, periods=n_days).date
        self.day = 0
        self.paths, self.true_vol, self.mkt_iv = {}, {}, {}
        for i, t in enumerate(tickers):
            base = 0.18 + 0.25 * rng.random()          # long-run vol between 18% and 43%
            v = np.empty(n_days)
            v[0] = base
            for d in range(1, n_days):
                jump = rng.normal(0.12, 0.04) if rng.random() < 0.015 else 0.0
                v[d] = max(0.08, v[d - 1] + 0.06 * (base - v[d - 1]) + 0.01 * rng.normal() + jump)
            daily = v / math.sqrt(252)
            rets = rng.normal(-0.5 * daily ** 2, daily)
            close = (50 + 400 * rng.random()) * np.exp(np.cumsum(rets))
            rng_hl = np.abs(rng.normal(0, daily * 0.8, n_days))
            high = close * np.exp(rng_hl)
            low = close * np.exp(-np.abs(rng.normal(0, daily * 0.8, n_days)))
            openp = np.r_[close[0], close[:-1]]
            self.paths[t] = pd.DataFrame({"Open": openp, "High": np.maximum.reduce([high, close, openp]),
                                          "Low": np.minimum.reduce([low, close, openp]), "Close": close},
                                         index=pd.to_datetime(self.dates))
            # Market's view of vol: exponentially smoothed true vol, plus a premium.
            ew = np.empty(n_days)
            ew[0] = base
            for d in range(1, n_days):
                ew[d] = 0.92 * ew[d - 1] + 0.08 * v[d]
            self.true_vol[t] = v
            self.mkt_iv[t] = ew * (1.12 + 0.06 * rng.normal(size=n_days)) + 0.01

    # --- clock ------------------------------------------------------------
    def set_day(self, i: int) -> None:
        self.day = i

    def today(self) -> dt.date:
        return self.dates[self.day]

    # --- data ---------------------------------------------------------------
    def history(self, ticker: str, days: int) -> pd.DataFrame:
        return self.paths[ticker].iloc[: self.day + 1].tail(days)

    def spot(self, ticker: str) -> float:
        return float(self.paths[ticker]["Close"].iloc[self.day])

    def _expiries(self) -> list[dt.date]:
        """Monthly style expiries: third Friday of the next four months."""
        today = self.today()
        out = []
        for k in range(0, 4):
            y, m = today.year + (today.month - 1 + k) // 12, (today.month - 1 + k) % 12 + 1
            first = dt.date(y, m, 1)
            fri = first + dt.timedelta(days=(4 - first.weekday()) % 7 + 14)
            if fri > today:
                out.append(fri)
        return out

    def chain(self, ticker: str, min_dte: int, max_dte: int, max_expiries: int = 3,
              only_expiry: dt.date | None = None) -> pd.DataFrame:
        S, today = self.spot(ticker), self.today()
        atm_iv = self.mkt_iv[ticker][self.day]
        step = 1.0 if S < 100 else (2.5 if S < 250 else 5.0)
        strikes = np.arange(round(S * 0.85 / step) * step, S * 1.15, step)
        rows = []
        # Seed noise by day and ticker so repeated calls on the same day agree.
        rng = np.random.default_rng(zlib.crc32(f"{ticker}-{self.day}".encode()))
        for exp in self._expiries():
            dte = (exp - today).days
            if only_expiry is not None:
                if exp != only_expiry:
                    continue
            elif dte < min_dte or dte > max_dte:
                continue
            T = dte / 365.0
            for K in strikes:
                m = math.log(K / S)
                for kind in ("call", "put"):
                    iv = max(0.05, atm_iv - 0.10 * m + 0.4 * m * m + 0.004 * rng.normal())
                    px = bs_price(S, K, T, self.r, iv, kind)
                    if px < 0.05:
                        continue
                    half = 0.01 + 0.015 * px
                    tag = f"{ticker}{exp:%y%m%d}{kind[0].upper()}{int(K * 1000):08d}"
                    rows.append({"contract": tag, "ticker": ticker, "kind": kind, "strike": float(K),
                                 "expiry": exp, "dte": dte, "T": T, "bid": round(px - half, 2),
                                 "ask": round(px + half, 2), "mid": px, "volume": 500,
                                 "open_interest": 2000, "spot": S})
        return pd.DataFrame(rows, columns=CHAIN_COLUMNS)


def filter_chain(chain: pd.DataFrame, spot: float, band: tuple, min_oi: int, max_rel_spread: float) -> pd.DataFrame:
    """Keep only contracts that are near the money, actively traded, and tightly quoted."""
    if chain.empty:
        return chain
    m = chain["strike"] / spot
    ok = (m >= band[0]) & (m <= band[1])
    ok &= chain["open_interest"] >= min_oi
    ok &= (chain["bid"] > 0) & (chain["ask"] > chain["bid"])
    ok &= (chain["ask"] - chain["bid"]) / chain["mid"] <= max_rel_spread
    return chain[ok].copy()
