"""Re-export of paper_trader.ai_backtest."""
import sys

from paper_trader import ai_backtest as _impl

if __name__ == "__main__":
    _impl.main()
else:
    sys.modules[__name__] = _impl
