"""Saved (hand-made) responses for the parsers. No network."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from soccer.config import copy_config  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


def fixture_json(name):
    return json.loads((FIX / name).read_text())


def fixture_text(name):
    return (FIX / name).read_text()


@pytest.fixture
def cfg():
    return copy_config()
