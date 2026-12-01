"""Loads soccer/config.yaml, the one place soccer thresholds live. Tests may pass their own copy."""
import copy
from pathlib import Path

import yaml

HERE = Path(__file__).parent


def load(path: Path | None = None) -> dict:
    return yaml.safe_load((path or HERE / "config.yaml").read_text())


CONFIG = load()


def copy_config() -> dict:
    return copy.deepcopy(CONFIG)


def league_of_slug(cfg: dict) -> dict:
    """ESPN league slug -> our league key, for the five leagues."""
    return {v["espn"]: k for k, v in cfg["leagues"].items()}


def all_slugs(cfg: dict) -> list[str]:
    """Every ESPN competition the engine reads: the five leagues, their cups and the three European competitions."""
    out = [v["espn"] for v in cfg["leagues"].values()]
    for slugs in cfg["competitions"]["cups"].values():
        out += slugs
    out += cfg["competitions"]["europe"]
    return list(dict.fromkeys(out))
