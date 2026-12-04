"""Tests for the cross-sport joiner. Run from the repository root:  python -m pytest model/cross/tests"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest


@pytest.fixture
def no_min_price(monkeypatch):
    """The standing rules without the minimum price a slip needs (owner, 4 December 2026): what the older tests describe."""
    from cross import build, parlays
    monkeypatch.setattr(parlays, "MIN_PRICE", None)
    monkeypatch.setitem(build.SETTINGS, "min_price", None)
