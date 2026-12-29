"""A build must not fit on a partial history: play-by-play is not in the repository, and the loader skips a season
whose file is absent (28 December 2026: a container holding 2026 only failed inside LightGBM on an empty frame)."""
import pandas as pd
import pytest

from attd import pipeline


def test_missing_history_names_absent_earlier_seasons():
    pbp = pd.DataFrame({"season": [2024, 2024, 2026]})
    assert pipeline.missing_history(pbp, [2023, 2024, 2025, 2026]) == [2023, 2025]
    assert pipeline.missing_history(pbp, [2024, 2026]) == []
    # the season being built may have no play-by-play yet (Week 1)
    assert pipeline.missing_history(pd.DataFrame({"season": [2025]}), [2025, 2026]) == []
    assert pipeline.missing_history(pd.DataFrame(), [2025, 2026]) == [2025]


def test_load_all_stops_with_a_clear_message(monkeypatch):
    monkeypatch.setattr(pipeline.D, "load_pbp", lambda seasons: pd.DataFrame({"season": [2026]}))
    with pytest.raises(SystemExit, match="No play-by-play for 2024, 2025"):
        pipeline.load_all([2024, 2025, 2026])
