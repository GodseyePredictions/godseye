"""Loads the soccer settings: soccer/config.yaml for the engine, and one file per league and season in
soccer/leagues/ (eng.1_2026.yaml ...), which become `leagues`, keyed by league id. Tests may pass their own copy."""
import copy
from pathlib import Path

import yaml

HERE = Path(__file__).parent


def load(path: Path | None = None, leagues_dir: Path | None = None) -> dict:
    cfg = yaml.safe_load((path or HERE / "config.yaml").read_text())
    cfg["leagues"] = {}
    for f in sorted((leagues_dir or HERE / "leagues").glob(f"*_{cfg['season']}.yaml")):
        lg = yaml.safe_load(f.read_text())
        cfg["leagues"][lg["id"]] = lg
    return cfg


def all_competitions(cfg: dict) -> dict:
    """{comp_id: kind} for every competition in the fixture graph: leagues, their cups, Europe, internationals."""
    out = {}
    for lg in cfg["leagues"].values():
        out[lg["id"]] = "league"
        out.update({cid: c["kind"] for cid, c in (lg.get("competitions") or {}).items()})
    out.update({cid: c["kind"] for cid, c in cfg["shared_competitions"].items()})
    return out


CONFIG = load()


def copy_config() -> dict:
    return copy.deepcopy(CONFIG)
