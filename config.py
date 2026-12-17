"""Settings for the screener and the paper trading rules. Change numbers here, not in the code."""

# Liquid US names with deep, active options markets.
UNIVERSE = ["SPY", "QQQ", "IWM", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "JPM", "XOM"]

# --- Realized volatility --------------------------------------------------
RV_WINDOW = 20            # trading days used for rolling realized vol (about one month)
HISTORY_DAYS = 120        # how much price history to pull each run
MAX_DAILY_MOVE = 0.25     # a one day close move above 25% in the RV window is treated as bad data
                          # (an unadjusted split or a bad print), and the ticker gets no new trades

# --- Which contracts we look at --------------------------------------------
MIN_DTE, MAX_DTE = 14, 60       # days to expiry: skip very short and very long dated options
MONEYNESS_BAND = (0.95, 1.05)   # strike / spot: stay near the money, where IV is most reliable
MIN_OPEN_INTEREST = 100
MAX_REL_SPREAD = 0.10           # skip contracts whose bid/ask gap is more than 10% of the mid
RISK_FREE_RATE = 0.04           # used in Black-Scholes; update when rates move a lot

# --- Signal thresholds (in vol points, 0.05 = 5 percentage points) --------
DEFAULT_ENTRY_THRESHOLD = 0.06  # used until enough history exists to calibrate
CALIBRATION_QUANTILE = 0.80     # entry threshold = 80th percentile of past |IV - RV|
CALIBRATION_MIN_OBS = 30
EXIT_THRESHOLD = 0.02           # close when |IV - RV| has shrunk back below this

# --- Simulated position rules ----------------------------------------------
CONTRACTS_PER_TRADE = 1
CONTRACT_MULTIPLIER = 100       # one US equity option covers 100 shares
MAX_OPEN_POSITIONS = 10
MAX_HOLD_DAYS = 20              # trading days
EXIT_DTE = 5                    # close before the last week, when gamma gets wild
HEDGE_COST_BPS = 1.0            # cost of trading the stock hedge, in basis points

# --- Where results go --------------------------------------------------------
LEDGER_PATH = "ledger/ledger.db"
REPORT_DIR = "reports"
DEMO_LEDGER_PATH = "demo_output/ledger.db"
DEMO_REPORT_DIR = "demo_output/reports"
