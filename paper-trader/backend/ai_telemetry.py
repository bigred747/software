"""Re-export of paper_trader.ai_telemetry."""
import sys

from paper_trader import ai_telemetry as _impl

sys.modules[__name__] = _impl
