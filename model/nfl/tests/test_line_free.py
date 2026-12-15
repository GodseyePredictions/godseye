"""Line-free (owner, 12 December 2026; the default from Week 15): no book line reaches a model input. NFL_LINE=graded
builds the earlier version for comparison."""
import pandas as pd

from attd import features as F
from attd.features import line_free, own_estimate


def _tgf():
    return pd.DataFrame({
        "game_id": ["g1", "g1"], "team": ["A", "B"], "opp": ["B", "A"],
        "implied": [27.0, 17.0], "implied_filled": [27.0, 17.0], "spread": [10.0, -10.0], "total_line": [44.0, 44.0],
        "pts_ewm": [24.0, 20.0], "pts_allowed_ewm": [18.0, 26.0]})


def test_default_is_line_free(monkeypatch):
    monkeypatch.delenv("NFL_LINE", raising=False)
    assert line_free()
    monkeypatch.setenv("NFL_LINE", "free")
    assert line_free()
    monkeypatch.setenv("NFL_LINE", "graded")
    assert not line_free()


def test_own_estimate_holds_no_book_line():
    t = own_estimate(_tgf()).set_index("team")
    # each row's pts_allowed_ewm is what its opponent allows. A: half its own 24, half the 18 B allows; B: 20 and 26
    assert t.loc["A", "implied_filled"] == 21.0 and t.loc["B", "implied_filled"] == 23.0
    assert t.loc["A", "spread"] == -2.0 and t.loc["B", "spread"] == 2.0
    assert (t.total_line == 44.0).all() and (t.implied == t.implied_filled).all()
    # the same answer whatever the book says
    other = _tgf().assign(implied=[10.0, 40.0], implied_filled=[10.0, 40.0], spread=[-30.0, 30.0], total_line=[50.0, 50.0])
    u = own_estimate(other).set_index("team")
    for c in ("implied_filled", "spread", "total_line", "implied"):
        assert (t[c] == u[c]).all()
    # the book's numbers are kept apart, for display only
    assert t.loc["A", "book_implied"] == 27.0 and t.loc["A", "book_spread"] == 10.0 and t.loc["A", "book_total"] == 44.0


def test_a_team_with_no_history_takes_the_league_default():
    d = _tgf(); d.loc[1, ["pts_ewm", "pts_allowed_ewm"]] = None
    t = own_estimate(d).set_index("team")
    assert t.loc["B", "implied_filled"] == 22.0 and t.loc["A", "implied_filled"] == 21.0


def test_wording_follows_the_setting(monkeypatch):
    monkeypatch.setenv("NFL_LINE", "graded")
    assert F.words("implied", "rated") == "implied"
    monkeypatch.delenv("NFL_LINE", raising=False)
    assert F.words("implied", "rated") == "rated"


def test_each_version_keeps_its_own_stored_fits(monkeypatch):
    monkeypatch.setenv("NFL_LINE", "graded")
    assert F.model_file("correlations.json").name == "correlations.json"
    monkeypatch.delenv("NFL_LINE", raising=False)
    assert F.model_file("correlations.json").name == "correlations.free.json"
    assert F.model_file("leg_correlations.json").exists()


def test_thresholds_follow_the_setting(monkeypatch):
    monkeypatch.setenv("NFL_LINE", "graded")
    assert [F.thresh(k) for k in ("fav", "big_fav", "low_team", "fav_style")] == [3.0, 7.0, 17.5, 25.5]
    monkeypatch.delenv("NFL_LINE", raising=False)
    assert [F.thresh(k) for k in ("fav", "big_fav", "low_team", "fav_style")] == [1.2, 4.6, 19.8, 24.9]
