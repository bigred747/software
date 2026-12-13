"""Keeps expected log lines from the code under test out of the unittest output.

Importing this module attaches a null handler to the ``paper_trader`` logger, so records are still
produced (``assertLogs`` keeps working) but nothing is written to stderr by the last-resort handler.
"""

from __future__ import annotations

import logging

_logger = logging.getLogger("paper_trader")
if not any(isinstance(handler, logging.NullHandler) for handler in _logger.handlers):
    _logger.addHandler(logging.NullHandler())
    _logger.propagate = False
