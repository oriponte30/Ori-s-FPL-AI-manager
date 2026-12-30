"""Phase 3 rank accuracy: Overall-league band + fair since-GW8 sample."""
import random

from core import overall_rank, worldrank
from ui import rank_display


def make_standings(totals, page_size=50):
    """Mock league-314 fetcher from a descending list of totals.

    Mirrors the real payload: rank = tied rank, rank_sort = position,
    has_next on every page but the last.  Counts requests.
    """
    totals = sorted(totals, reverse=True)
    calls = []

    def fetch(page):
        calls.append(page)
        start = (page - 1) * page_size
        chunk = totals[start:start + page_size]
        results = []
        for i, total in enumerate(chunk):
            pos = start + i + 1
            tied_rank = totals.index(total) + 1
            results.append({"total": total, "rank": tied_rank,
                            "rank_sort": pos, "entry": pos})
        return {"standings": {"results": results,
                              "has_next": start + page_size < len(totals)}}

    fetch.calls = calls
    return fetch


def band(points, totals, **kw):
    fetch = make_standings(totals)
    out = overall_rank.overall_rank_band(
        points, total_players=len(totals), fetch_page=fetch,
        delay_s=0, sleep=lambda s: None, **kw)
    return out, fetch


# ---- Overall-league band -------------------------------------------------

def test_band_exact_unique_total():
    totals = list(range(2000, 0, -1))  # 2000 managers, all distinct
    out, fetch = band(1500, totals)
    assert out["rank_best"] == out["rank_worst"] == 501
    assert out["tied"] == 1
    assert out["total_players"] == 2000
    assert out["requests"] == len(set(fetch.calls)) <= 40


def test_band_ties_report_range():
    totals = [1000] * 3 + [900] * 120 + [800] * 10
    out, _ = band(900, totals)
    assert out["rank_best"] == 4
    assert out["rank_worst"] == 123
    assert out["tied"] == 120  # tie spans three 50-row pages


def test_band_unoccupied_total_slots_in():
    totals = [1000, 990, 980, 970]
    out, _ = band(985, totals)
    assert out["rank_best"] == out["rank_worst"] == 3
    assert out["tied"] == 0


def test_band_above_leader():
    out, _ = band(5000, [1000, 900, 800])
    assert out["above_leader"] and out["rank_best"] == 1


def test_band_below_last():
    out, _ = band(10, [1000, 900, 800])
    assert out["below_last"] and out["rank_best"] == 4


def test_band_equal_to_leader_and_last():
    totals = [1000, 1000, 500, 100]
    out, _ = band(1000, totals)
    assert (out["rank_best"], out["rank_worst"]) == (1, 2)
    out, _ = band(100, totals)
    assert (out["rank_best"], out["rank_worst"]) == (4, 4)


def test_band_unknown_field_size_discovers_last_page():
    totals = list(range(5000, 0, -1))
    fetch = make_standings(totals)
    out = overall_rank.overall_rank_band(2500, fetch_page=fetch, delay_s=0,
                                         sleep=lambda s: None,
                                         max_requests=40)
    assert out["rank_best"] == 2501
    assert out["total_players"] == 5000


def test_band_bounded_requests_for_large_field():
    totals = list(range(1_000_000, 0, -1))
    out, fetch = band(618, totals)
    assert out["rank_best"] == 1_000_000 - 618 + 1
    assert out["requests"] <= 40


def test_band_graceful_failure():
    def boom(page):
        raise RuntimeError("network down")
    assert overall_rank.overall_rank_band(618, fetch_page=boom,
                                          delay_s=0) is None
    assert overall_rank.overall_rank_band(618, fetch_page=lambda p: {},
                                          delay_s=0) is None
    assert overall_rank.overall_rank_band("x", fetch_page=boom) is None
    # Budget exhaustion is a clean None, not a partial/wrong band.
    fetch = make_standings(list(range(100000, 0, -1)))
    assert overall_rank.overall_rank_band(
        500, total_players=100000, fetch_page=fetch, delay_s=0,
        max_requests=3) is None


def test_band_rate_limit_delay_between_requests():
    sleeps = []
    fetch = make_standings(list(range(10000, 0, -1)))
    out = overall_rank.overall_rank_band(5000, total_players=10000,
                                         fetch_page=fetch, delay_s=0.1,
                                         sleep=sleeps.append)
    assert out is not None
    assert len(sleeps) == out["requests"] - 1
    assert all(s == 0.1 for s in sleeps)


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
    band = {"points": 618, "rank_best": 9_000_000, "rank_worst": 9_050_000,
            "total_players": 13_000_000, "above_leader": False,
            "below_last": False}
    line = rank_display.band_text(band)
    assert "from-GW1" in line and "not its rank" in line
    assert "9,000,000-9,050,000" in line


def test_display_fallback_states():
    assert "still building" in rank_display.estimate_text(
        {"ready": False, "n": 12, "need": 200}, 618, 8, 17)
    assert "still building" in rank_display.estimate_text(None, 618, 8, 17)
    assert rank_display.sample_text({"ready": False}) is None
    assert rank_display.band_text(None) is None
    above = {"points": 2000, "rank_best": 1, "rank_worst": 1,
             "total_players": 100, "above_leader": True, "below_last": False}
    assert "above the current Overall leader" in rank_display.band_text(above)
    below = {"points": 1, "rank_best": 101, "rank_worst": 101,
             "total_players": 100, "above_leader": False, "below_last": True}
    assert "below the last manager" in rank_display.band_text(below)


def test_band_declared_total_exceeds_standings():
    # Real league 314: bootstrap total_players counts teams not yet in
    # the standings, so pages near the declared end are empty.
    totals = list(range(2000, 0, -1))
    fetch = make_standings(totals)
    out = overall_rank.overall_rank_band(
        1500, total_players=2600, fetch_page=fetch, delay_s=0,
        sleep=lambda s: None)
    assert out["rank_best"] == 501
    out = overall_rank.overall_rank_band(
        0, total_players=2600, fetch_page=make_standings(totals),
        delay_s=0, sleep=lambda s: None)
    assert out["below_last"] and out["rank_best"] == 2001
