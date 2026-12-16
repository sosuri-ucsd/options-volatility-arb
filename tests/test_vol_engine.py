"""Sanity checks on the math. Run with:  python -m pytest -q"""
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vol_engine import (bs_greeks, bs_price, calibrate_threshold, implied_vol,  # noqa: E402
                        realized_vol_close, realized_vol_parkinson)

S, K, T, r, vol = 100.0, 105.0, 0.25, 0.04, 0.30


def test_put_call_parity():
    c = bs_price(S, K, T, r, vol, "call")
    p = bs_price(S, K, T, r, vol, "put")
    assert abs((c - p) - (S - K * math.exp(-r * T))) < 1e-9


def test_implied_vol_round_trip():
    for kind in ("call", "put"):
        px = bs_price(S, K, T, r, vol, kind)
        assert abs(implied_vol(px, S, K, T, r, kind) - vol) < 1e-5


def test_implied_vol_rejects_impossible_price():
    assert math.isnan(implied_vol(0.01, 150.0, 100.0, 0.25, r, "call"))  # below intrinsic


def test_greeks_match_finite_differences():
    for kind in ("call", "put"):
        g = bs_greeks(S, K, T, r, vol, kind)
        h = 0.01
        delta_fd = (bs_price(S + h, K, T, r, vol, kind) - bs_price(S - h, K, T, r, vol, kind)) / (2 * h)
        gamma_fd = (bs_price(S + h, K, T, r, vol, kind) - 2 * bs_price(S, K, T, r, vol, kind)
                    + bs_price(S - h, K, T, r, vol, kind)) / h ** 2
        vega_fd = (bs_price(S, K, T, r, vol + 0.01, kind) - bs_price(S, K, T, r, vol - 0.01, kind)) / 2
        theta_fd = bs_price(S, K, T - 1 / 365, r, vol, kind) - bs_price(S, K, T, r, vol, kind)
        assert abs(g["delta"] - delta_fd) < 1e-4
        assert abs(g["gamma"] - gamma_fd) < 1e-3
        assert abs(g["vega"] - vega_fd) < 1e-3
        assert abs(g["theta"] - theta_fd) < 2e-3


def test_realized_vol_recovers_true_vol():
    rng = np.random.default_rng(0)
    daily = 0.25 / math.sqrt(252)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, daily, 5000))))
    rv = realized_vol_close(close, window=5000 - 1).iloc[-1]
    assert abs(rv - 0.25) < 0.01


def test_parkinson_is_in_the_right_ballpark():
    rng = np.random.default_rng(1)
    daily = 0.25 / math.sqrt(252)
    rows = []
    for _ in range(3000):
        path = np.cumsum(rng.normal(0, daily / math.sqrt(390), 390))  # 390 one-minute steps
        rows.append((np.exp(path.max()), np.exp(path.min())))
    hi, lo = map(pd.Series, zip(*rows))
    pk = realized_vol_parkinson(hi, lo, window=3000).iloc[-1]
    assert 0.22 < pk < 0.26  # discrete sampling biases it slightly low


def test_threshold_uses_default_until_enough_history():
    assert calibrate_threshold(pd.Series([0.1] * 5), default=0.06) == 0.06
    hist = pd.Series(np.linspace(-0.10, 0.10, 101))
    assert abs(calibrate_threshold(hist, default=0.06) - 0.08) < 1e-9
