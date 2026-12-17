"""End to end: run a short simulated market through the full daily cycle."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config as C  # noqa: E402
from data_feed import SimulatedFeed  # noqa: E402
from main import run_cycle  # noqa: E402
from position_tracker import Ledger  # noqa: E402


def test_pipeline_runs_and_hedges(tmp_path):
    C.UNIVERSE = ["AAA", "BBB", "CCC"]
    feed = SimulatedFeed(C.UNIVERSE, n_days=90, seed=3)
    ledger = Ledger(str(tmp_path / "l.db"))
    for i in range(30, 90):
        feed.set_day(i)
        run_cycle(feed, ledger, str(tmp_path / "rep"), str(tmp_path / "csv"), "SIMULATED")
    pos = ledger.table("positions")
    marks = ledger.table("marks")
    assert len(pos) > 0, "expected at least one simulated trade"
    assert (marks["delta"].abs() < 1e-6).all(), "every mark should be delta neutral after re-hedging"
    assert os.path.exists(tmp_path / "rep" / "latest.md")
    assert os.path.exists(tmp_path / "csv" / "positions.csv")


def test_yahoo_history_drops_empty_rows():
    """A trailing row with no prices must not turn spot or realized vol into NaN."""
    import numpy as np
    import pandas as pd
    from data_feed import YahooFeed

    idx = pd.date_range("2026-11-01", periods=40, freq="B", tz="America/New_York")
    px = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0,
                       "Close": np.linspace(100, 110, 40)}, index=idx)
    px.iloc[-1] = np.nan

    class FakeTicker:
        def __init__(self, t): pass
        def history(self, **kw): return px.copy()

    class FakeYF:
        Ticker = FakeTicker

    feed = YahooFeed.__new__(YahooFeed)
    feed.yf, feed._cache = FakeYF(), {}
    h = feed.history("SPY", 30)
    assert len(h) == 30 and not h["Close"].isna().any()
    assert abs(feed.spot("SPY") - px["Close"].iloc[-2]) < 1e-9
