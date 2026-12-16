"""Volatility math: realized vol, Black-Scholes prices, Greeks, implied vol, and the screener.

Everything in here is pure math on numbers and DataFrames. No network calls, so it is easy
to test (see tests/test_vol_engine.py).

Conventions
-----------
* Volatility is annualized and written as a decimal (0.20 means 20%).
* Time to expiry T is in years (calendar days / 365).
* Theta is reported per calendar day, vega per 1 vol point (a 1% move in vol).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

TRADING_DAYS = 252


# ---------------------------------------------------------------------------
# Realized volatility: how much the stock actually moved
# ---------------------------------------------------------------------------

def realized_vol_close(close: pd.Series, window: int = 20) -> pd.Series:
    """Rolling close-to-close realized volatility, annualized.

    Take daily log returns, measure their standard deviation over the last `window`
    days, then scale by sqrt(252) to turn a daily number into a yearly one.
    """
    log_ret = np.log(close / close.shift(1))
    return log_ret.rolling(window).std() * math.sqrt(TRADING_DAYS)


def realized_vol_parkinson(high: pd.Series, low: pd.Series, window: int = 20) -> pd.Series:
    """Rolling Parkinson realized volatility, annualized.

    Uses each day's high and low instead of only the close, so it squeezes more
    information out of each day. Formula: var = mean(ln(H/L)^2) / (4 ln 2).
    """
    hl = np.log(high / low) ** 2
    var = hl.rolling(window).mean() / (4.0 * math.log(2.0))
    return np.sqrt(var * TRADING_DAYS)


# ---------------------------------------------------------------------------
# Black-Scholes pricing and Greeks
# ---------------------------------------------------------------------------

def _d1_d2(S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0):
    sqrtT = math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / (sigma * sqrtT)
    return d1, d1 - sigma * sqrtT


def bs_price(S: float, K: float, T: float, r: float, sigma: float, kind: str, q: float = 0.0) -> float:
    """Black-Scholes price of a European call ('call') or put ('put')."""
    if T <= 0 or sigma <= 0:
        return max(S - K, 0.0) if kind == "call" else max(K - S, 0.0)
    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    if kind == "call":
        return S * math.exp(-q * T) * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
    return K * math.exp(-r * T) * norm.cdf(-d2) - S * math.exp(-q * T) * norm.cdf(-d1)


def bs_greeks(S: float, K: float, T: float, r: float, sigma: float, kind: str, q: float = 0.0) -> dict:
    """Delta, gamma, vega (per vol point), theta (per calendar day) for ONE option on ONE share."""
    if T <= 0 or sigma <= 0:
        itm = (S > K) if kind == "call" else (S < K)
        delta = (1.0 if itm else 0.0) if kind == "call" else (-1.0 if itm else 0.0)
        return {"delta": delta, "gamma": 0.0, "vega": 0.0, "theta": 0.0}
    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    pdf = norm.pdf(d1)
    disc_q, disc_r = math.exp(-q * T), math.exp(-r * T)
    gamma = disc_q * pdf / (S * sigma * math.sqrt(T))
    vega = S * disc_q * pdf * math.sqrt(T) / 100.0
    common = -S * disc_q * pdf * sigma / (2 * math.sqrt(T))
    if kind == "call":
        delta = disc_q * norm.cdf(d1)
        theta = common - r * K * disc_r * norm.cdf(d2) + q * S * disc_q * norm.cdf(d1)
    else:
        delta = -disc_q * norm.cdf(-d1)
        theta = common + r * K * disc_r * norm.cdf(-d2) - q * S * disc_q * norm.cdf(-d1)
    return {"delta": delta, "gamma": gamma, "vega": vega, "theta": theta / 365.0}


def implied_vol(price: float, S: float, K: float, T: float, r: float, kind: str, q: float = 0.0) -> float:
    """Back out the volatility that makes Black-Scholes equal the market price.

    Black-Scholes price goes up smoothly as vol goes up, so there is exactly one answer.
    We find it with Brent's root finder between 0.1% and 500% vol. Returns NaN when the
    price is outside what any volatility could produce (for example below intrinsic value).
    """
    if T <= 0 or price <= 0:
        return float("nan")
    lo, hi = 1e-3, 5.0

    def f(s: float) -> float:
        return bs_price(S, K, T, r, s, kind, q) - price

    try:
        if f(lo) > 0 or f(hi) < 0:
            return float("nan")
        return brentq(f, lo, hi, xtol=1e-6, maxiter=200)
    except (ValueError, RuntimeError):
        return float("nan")


# ---------------------------------------------------------------------------
# The screener: where does implied vol disagree with realized vol?
# ---------------------------------------------------------------------------

def add_iv_and_greeks(chain: pd.DataFrame, spot: float, r: float, q: float = 0.0) -> pd.DataFrame:
    """Compute our own implied vol (from the bid/ask mid) and Greeks for every contract.

    We do not trust the data vendor's IV column. Solving it ourselves keeps every
    number on the same model and the same rate assumptions.
    """
    out = chain.reset_index(drop=True).copy()
    ivs, greeks = [], []
    for row in out.itertuples(index=False):
        iv = implied_vol(row.mid, spot, row.strike, row.T, r, row.kind, q)
        ivs.append(iv)
        if np.isfinite(iv):
            greeks.append(bs_greeks(spot, row.strike, row.T, r, iv, row.kind, q))
        else:
            greeks.append({"delta": np.nan, "gamma": np.nan, "vega": np.nan, "theta": np.nan})
    out["iv"] = ivs
    return pd.concat([out, pd.DataFrame(greeks)], axis=1)


def screen(chain: pd.DataFrame, rv: float, threshold: float, min_iv: float = 0.02) -> pd.DataFrame:
    """Flag contracts whose implied vol is far from realized vol.

    spread = IV - RV (in vol points). A positive spread means options are pricing in
    more movement than the stock has actually shown, so the option looks expensive
    and the signal is SELL_VOL. A spread below -threshold means the option looks cheap
    and the signal is BUY_VOL.
    """
    df = chain.dropna(subset=["iv"]).copy()
    df = df[df["iv"] > min_iv]
    df["rv"] = rv
    df["spread"] = df["iv"] - rv
    df["signal"] = np.where(df["spread"] > threshold, "SELL_VOL",
                            np.where(df["spread"] < -threshold, "BUY_VOL", "NONE"))
    return df.sort_values("spread", key=lambda s: s.abs(), ascending=False)


def calibrate_threshold(history: pd.Series, default: float, quantile: float = 0.80,
                        min_obs: int = 30, floor: float = 0.02) -> float:
    """Pick the entry threshold from the spreads we have seen before.

    Implied vol usually sits a little above realized vol (traders pay a premium for
    insurance). If we used a fixed tiny threshold we would flag almost everything. So we
    use the 80th percentile of the absolute spreads logged so far: only the most extreme
    fifth of readings count as a signal. Until we have `min_obs` readings we fall back
    to the default from config.py.
    """
    h = history.dropna().abs()
    if len(h) < min_obs:
        return default
    return max(float(h.quantile(quantile)), floor)
