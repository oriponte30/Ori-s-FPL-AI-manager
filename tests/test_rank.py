"""Phase 3 rank accuracy: fair since-GW8 sample only."""
import random

from core import worldrank
from ui import rank_display



# ---- Fair sample: bias fix, CI, distribution -----------------------------

def test_summarize_totals_percentile_and_distribution():
    totals = list(range(0, 101, 10))  # 0,10,...,100
    s = worldrank.summarize_totals(totals, 50)
    assert s["n"] == 11 and s["median"] == 50 and s["mean"] == 50
    # 5 below + half the tie at 50 -> 50th percentile.
    assert abs(s["percentile"] - 50.0) < 1e-9
    assert s["percentile_lo"] < 50 < s["percentile_hi"]
    assert s["p25"] == 25 and s["p75"] == 75
    assert worldrank.summarize_totals([], 50) is None


def test_wilson_ci_shrinks_with_sample():
    small = worldrank.summarize_totals([0, 100] * 5, 50)
    big = worldrank.summarize_totals([0, 100] * 500, 50)
    assert (big["percentile_hi"] - big["percentile_lo"]
            < small["percentile_hi"] - small["percentile_lo"])


def test_stratified_ids_spread_and_exclude():
    rng = random.Random(7)
    ids = worldrank.stratified_ids(1_000_000, 100, rng, exclude={1, 2, 3})
    assert len(ids) == len(set(ids)) == 100
    assert not ({1, 2, 3} & set(ids))
    deciles = {min(9, (i - 1) // 100_000) for i in ids}
    assert deciles == set(range(10))  # every ID-era stratum represented
    assert worldrank.stratified_ids(100, 0, rng) == []


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows
    def cursor(self):
        return self
    def execute(self, *a, **k):
        return self
    def fetchall(self):
        return self._rows
    def close(self):
        pass


def _patch_estimate(monkeypatch, rows):
    from contextlib import contextmanager
    from core import auth

    @contextmanager
    def fake_connect():
        yield _FakeConn(rows), "?"
    monkeypatch.setattr(auth, "_connect", fake_connect)
    monkeypatch.setattr(worldrank, "get_meta",
                        lambda k, d=None: 13_000_000 if k == "total_players" else d)
    monkeypatch.setattr(worldrank, "coverage", lambda a, b: None)


def test_estimate_excludes_not_found_and_partial(monkeypatch):
    # 300 full-window managers on 600, plus legacy 0-point not-found rows
    # and partial-window rows that must not flatter the AI.
    rows = [(600, 10)] * 300 + [(0, 0)] * 300 + [(100, 3)] * 300
    _patch_estimate(monkeypatch, rows)
    est = worldrank.estimate(618, 8, 17)
    assert est["ready"] and est["cohort"] == "full_window"
    assert est["n"] == 300 and est["n_full"] == 300
    assert est["excluded_invalid"] == 300
    assert est["excluded_partial"] == 300
    assert est["percentile"] == 100.0
    assert est["distribution"]["median"] == 600


def test_estimate_not_ready_state(monkeypatch):
    _patch_estimate(monkeypatch, [(0, 0)] * 500)
    est = worldrank.estimate(618, 8, 17)
    assert not est["ready"] and est["n"] == 0
    assert est["excluded_invalid"] == 500


def test_collect_never_stores_not_found(monkeypatch):
    saved = {}
    monkeypatch.setattr(worldrank, "init_tables", lambda: None)
    monkeypatch.setattr(worldrank, "_known", lambda: {})
    monkeypatch.setattr(worldrank, "set_meta", lambda *a, **k: None)
    monkeypatch.setattr(worldrank, "_save",
                        lambda rows, a, b: saved.update(rows=rows))
    monkeypatch.setattr(worldrank, "_record_coverage",
                        lambda *a, **k: saved.update(cov=k))
    # Every drawn ID is a 404 (fetcher returns None, allow_404 style).
    out = worldrank.collect(8, 17, total_players=100000, max_new=20,
                            budget_s=5, workers=4, fetcher=lambda i: None,
                            rng=random.Random(3))
    assert out == {"added": 0, "refreshed": 0}
    assert saved["rows"] == []  # nothing stored as a 0-point manager
    assert saved["cov"]["attempted"] == 20
    assert saved["cov"]["not_found"] == 20
    assert saved["cov"]["found"] == 0


# ---- Display states -------------------------------------------------------

def _ready_est():
    return {"ready": True, "n": 3900, "total_players": 13_000_000,
            "percentile": 72.0, "percentile_lo": 70.5, "percentile_hi": 73.4,
            "rank": 3_640_000, "rank_lo": 3_458_000, "rank_hi": 3_835_000,
            "cohort": "full_window", "excluded_partial": 120,
            "excluded_invalid": 45,
            "coverage": {"attempted": 5000, "found": 3900,
                         "not_found": 1000, "errors": 100, "coverage": 0.78},
            "distribution": {"mean": 560, "min": 200, "p10": 430,
                             "p25": 500, "median": 560, "p75": 620,
                             "p90": 680, "max": 900}}


def test_display_ready_states_are_honest():
    text = rank_display.estimate_text(_ready_est(), 618, 8, 17)
    assert "618 net pts in GW8-17" in text
    assert "72.0%" in text and "95% CI" in text
    sample = rank_display.sample_text(_ready_est())
    assert "3,900 managers" in sample and "coverage 78%" in sample
    assert "never counted as 0" in sample and "median 560" in sample

def test_display_fallback_states():
    assert "still building" in rank_display.estimate_text(
        {"ready": False, "n": 12, "need": 200}, 618, 8, 17)
    assert "still building" in rank_display.estimate_text(None, 618, 8, 17)
    assert rank_display.sample_text({"ready": False}) is None



def test_headline_rank_is_fair_since_gw8_only():
    shown = rank_display.estimate_text(_ready_est(), 618, 8, 17)
    shown += rank_display.sample_text(_ready_est())
    shown += rank_display.METHODOLOGY
    assert "95% CI" in shown
    assert "3,900 managers" in shown
    assert "coverage 78%" in shown
    assert "Overall" not in shown
    assert "band" not in shown.lower()
    assert not hasattr(rank_display, "band_text")
