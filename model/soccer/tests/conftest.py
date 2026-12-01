"""Saved ESPN responses (trimmed) and a made-up Understat page in its published format. No network."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from soccer.config import copy_config  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
KNOWN = "2026-11-28T22:00:00+00:00"


def fixture_json(name):
    return json.loads((FIX / name).read_text())


def understat_page(**variables) -> str:
    """A page carrying variables the way Understat embeds them: JSON.parse('...') with \\x escapes."""
    out = "<html><script>"
    for name, value in variables.items():
        esc = "".join(c if c.isalnum() or c == " " else "\\x%02X" % ord(c) for c in json.dumps(value))
        out += f"\n\tvar {name} \t= JSON.parse('{esc}');"
    return out + "</script></html>"


@pytest.fixture
def cfg():
    return copy_config()


@pytest.fixture
def summary():
    return fixture_json("espn_summary.json")
