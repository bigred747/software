"""Re-export of paper_trader.ai_engine."""
import sys

from paper_trader import ai_engine as _impl

sys.modules[__name__] = _impl
