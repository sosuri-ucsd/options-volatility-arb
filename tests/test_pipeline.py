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
