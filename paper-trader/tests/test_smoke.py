"""Hourly watchdog smoke suite. The checks live in the shipped module."""

import pytest

from paper_trader import smoke_checks


@pytest.mark.parametrize("name,check", smoke_checks.CHECKS, ids=[name for name, _ in smoke_checks.CHECKS])
def test_smoke(name, check):
    assert check(smoke_checks.ROOT)
