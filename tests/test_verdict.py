from app.verdict import AI, HUMAN, UNSURE, ScoreTracker, Thresholds, verdict_for

T = Thresholds(ai_above=0.70, human_below=0.40)


def test_verdict_bands():
    assert verdict_for(0.95, T) == AI
    assert verdict_for(0.71, T) == AI
    assert verdict_for(0.55, T) == UNSURE
    assert verdict_for(0.39, T) == HUMAN
    assert verdict_for(0.0, T) == HUMAN


def test_verdict_edges_fall_in_unsure():
    assert verdict_for(0.70, T) == UNSURE  # needs to be above 0.70 to be AI
    assert verdict_for(0.40, T) == UNSURE  # needs to be below 0.40 to be human


def test_tracker_waits_for_enough_windows():
    tr = ScoreTracker(min_windows=2)
    tr.add(0.9)
    assert not tr.ready
    tr.add(0.9)
    assert tr.ready


def test_tracker_smooths_one_noisy_window():
    tr = ScoreTracker(alpha=0.4, min_windows=2)
    for s in (0.9, 0.9, 0.9):
        tr.add(s)
    tr.add(0.0)  # one bad window
    assert verdict_for(tr.value, T) in (AI, UNSURE)
    assert tr.value > 0.4


def test_tracker_clamps_scores():
    tr = ScoreTracker()
    assert tr.add(1.7) == 1.0
    assert tr.add(-3) >= 0.0
