"""Phase 2: public proof page gating, JSON export, internal hiding.

The sealed gameweek uses sentinel player ids (901-915), a sentinel reason
and a sentinel salt, so any leak into the public dictionary, the JSON
export or the internal next-week model is caught by a plain text scan.
"""
import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone

from core import proof, proof_public

DEADLINE = datetime(2027, 1, 1, 18, 30, tzinfo=timezone.utc)  # GW19 20:30 IST
BEFORE = DEADLINE - timedelta(hours=5)
AFTER = DEADLINE + timedelta(minutes=1)
GW20_DEADLINE = DEADLINE + timedelta(days=7)
SENTINEL_IDS = list(range(901, 916))


def make_record(gw=19, ids=None, **overrides):
    ids = list(ids or SENTINEL_IDS)
    record = {
        "gw": gw,
        "ids": list(ids),
        "played_ids": list(ids),
        "info": {pid: {"order": i + 1, "is_cap": i == 0,
                       "is_vice": i == 1} for i, pid in enumerate(ids)},
        "bank": 0.3,
        "buy": {pid: 5.0 for pid in ids},
        "ft_before": 1,
        "ft_after": 1,
        "chip": None,
        "transfers": [],
        "hit": 0,
        "reason": "SENTINEL_REASON",
        "auto": False,
        "start": False,
    }
    record.update(overrides)
    return record


def make_lock(record=None, now=BEFORE, deadline=DEADLINE,
              prev=proof.GENESIS_HASH, **kw):
    kw.setdefault("salt", "ab" * 32)
    return proof.create_lock(record or make_record(), deadline, prev,
                             now=now, **kw)


def history_fixture():
    """GW8-17 style scored history plus a sealed GW19 week record."""
    weeks, results = {}, {}
    for gw in range(8, 18):
        weeks[gw] = make_record(gw=gw, ids=range(1, 16), reason="past")
        results[gw] = {
            "net": 50 + gw, "gross": 54 + gw, "hit": 4, "chip": None,
            "captain": 1, "captain_was_vice": False,
            "autosubs": [(12, 3)],
            "players": [{"id": pid, "pts": pid, "mult": 2 if pid == 1 else 1,
                         "role": "xi" if pid <= 11 else "bench"}
                        for pid in range(1, 16)],
        }
    weeks[19] = make_record()
    return weeks, results


def deadlines():
    return {gw: DEADLINE - timedelta(days=(19 - gw) * 7)
            for gw in range(8, 20)} | {20: GW20_DEADLINE}


def all_keys(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from all_keys(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            yield from all_keys(value)


def assert_no_sealed_leak(public):
    text = proof_public.public_json(public)
    for sentinel in ("ab" * 32, "SENTINEL_REASON", "901", "915"):
        assert sentinel not in text, sentinel
    sealed_scope = {"focus": public["focus"], "weeks": public["weeks"],
                    "commitments": public["commitments"],
                    "chain": public["chain"]}
    leaked = proof_public.SEALED_KEYS & set(all_keys(sealed_scope))
    assert not leaked, leaked


# ---- sealed before the deadline -------------------------------------------------

def test_sealed_public_view_shows_only_commitment():
    lock = make_lock()
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=BEFORE)
    focus = public["focus"]
    assert focus["gw"] == 19
    assert focus["state"] == proof_public.LOCKED_SEALED
    assert focus["binding_commitment"]["commitment"] == lock["commitment"]
    assert focus["binding_commitment"]["locked_at"]
    assert focus["seconds_to_deadline"] == 5 * 3600
    assert focus["countdown"] == "05:00:00"
    assert_no_sealed_leak(public)


def test_sealed_one_second_before_deadline_and_revealed_at_deadline():
    lock = make_lock()
    weeks, results = history_fixture()
    just_before = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(),
        now=DEADLINE - timedelta(seconds=1))
    assert just_before["focus"]["state"] == proof_public.LOCKED_SEALED
    assert_no_sealed_leak(just_before)
    at = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=DEADLINE)
    assert at["focus"]["state"] == proof_public.REVEALED_VERIFIED


def test_awaiting_lock_state_without_commitment():
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [], weeks, results, deadlines(), now=BEFORE)
    assert public["focus"]["state"] == proof_public.AWAITING_LOCK
    assert public["focus"]["binding_commitment"] is None
    assert_no_sealed_leak(public)


def test_unknown_deadline_never_reveals():
    lock = make_lock()
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock], weeks, results, {}, now=AFTER)
    assert public["focus"]["state"] == proof_public.LOCKED_SEALED
    assert_no_sealed_leak(public)


def test_stored_deadline_mismatch_withholds_record():
    # A lock claiming an earlier deadline than FPL's must not reveal early
    # relative to the real deadline, and is flagged after it.
    lock = make_lock(deadline=DEADLINE - timedelta(days=1),
                     now=BEFORE - timedelta(days=2))
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=AFTER)
    assert public["focus"]["state"] == proof_public.REVEALED_FAILED
    assert_no_sealed_leak(public)


# ---- revealed at/after the deadline --------------------------------------------

def test_revealed_at_deadline_without_revealed_at_bookkeeping():
    # revealed_at is written by the hourly runner and may lag; the
    # deadline itself is the reveal moment for the read-only page.
    lock = make_lock()
    assert lock["revealed_at"] is None
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=AFTER)
    focus = public["focus"]
    assert focus["state"] == proof_public.REVEALED_VERIFIED
    binding = focus["binding_commitment"]
    assert binding["salt"] == "ab" * 32
    assert binding["record"]["captain"] == 901
    assert binding["record"]["vice"] == 902
    assert binding["record"]["xi"] == SENTINEL_IDS[:11]
    assert binding["record"]["bench"] == SENTINEL_IDS[11:]
    assert binding["verification"]["ok"] is True
    # Independent recomputation from the published values only.
    digest = hashlib.sha256(
        (binding["salt"] + "\n" + binding["canonical_record"]
         + "\n" + binding["prev_hash"]).encode("utf-8")).hexdigest()
    assert digest == binding["commitment"]


def test_revealed_tampered_record_fails_verification():
    lock = make_lock()
    tampered = dict(lock["record"], captain=902)
    lock = dict(lock, record=tampered)
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=AFTER)
    assert public["focus"]["state"] == proof_public.REVEALED_FAILED
    assert public["chain"]["ok"] is False
    assert any("GW19" in e for e in public["chain"]["errors"])


def test_free_hit_and_chip_revealed():
    record = make_record(chip="FH")
    lock = make_lock(record=record)
    weeks, results = history_fixture()
    weeks[19] = record
    public = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=AFTER)
    revealed = public["focus"]["binding_commitment"]["record"]
    assert revealed["chip"] == "FH"
    assert revealed["played_ids"] == SENTINEL_IDS
    assert revealed["transfers"] == []


def test_multiple_versions_all_hashes_latest_binding():
    first = make_lock(now=BEFORE - timedelta(hours=2), version=1)
    changed = make_record(reason="changed")
    second = proof.create_lock(changed, DEADLINE, proof.GENESIS_HASH,
                               now=BEFORE, version=2, salt="cd" * 32)
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [first, second], weeks, results, deadlines(), now=BEFORE)
    views = public["focus"]["commitments"]
    assert [v["version"] for v in views] == [1, 2]
    assert [v["binding"] for v in views] == [False, True]
    assert public["focus"]["binding_commitment"]["commitment"] \
        == second["commitment"]
    assert_no_sealed_leak(public)
    after = proof_public.build_public_proof(
        [first, second], weeks, results, deadlines(), now=AFTER)
    assert all("record" in v for v in after["focus"]["commitments"])


def test_late_lock_after_deadline_is_not_binding():
    late = dict(make_lock(version=1),
                locked_at=AFTER.isoformat())  # stored after the deadline
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [late], weeks, results, deadlines(), now=AFTER)
    assert public["focus"]["state"] == proof_public.GAP
    assert public["gaps"] == [19]


def test_gap_week_is_shown_not_backfilled():
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [], weeks, results, deadlines(), now=AFTER)
    assert public["focus"]["state"] == proof_public.GAP
    assert public["gaps"] == [19]
    assert public["chain"]["ok"] is False
    assert_no_sealed_leak(public)


# ---- chain + history -------------------------------------------------------------

def test_chain_links_across_weeks_and_sealed_linkage_is_public():
    lock19 = make_lock()
    record20 = make_record(gw=20, ids=range(1001, 1016), reason="gw20")
    lock20 = proof.create_lock(record20, GW20_DEADLINE,
                               lock19["commitment"], now=AFTER,
                               salt="ef" * 32)
    weeks, results = history_fixture()
    weeks[20] = record20
    public = proof_public.build_public_proof(
        [lock19, lock20], weeks, results, deadlines(), now=AFTER)
    assert public["focus"]["gw"] == 20
    assert public["focus"]["state"] == proof_public.LOCKED_SEALED
    chain = public["chain"]
    assert chain["ok"] is True
    assert chain["revealed_verified"] == 1
    assert [link["links_to_previous"] for link in chain["links"]] \
        == [True, True]
    text = proof_public.public_json(public)
    assert "ef" * 32 not in text and "1001" not in text


def test_chain_break_is_reported():
    lock19 = make_lock()
    record20 = make_record(gw=20, ids=range(1001, 1016))
    lock20 = proof.create_lock(record20, GW20_DEADLINE, "0" * 64,
                               now=AFTER, salt="ef" * 32)
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock19, lock20], weeks, results, deadlines(), now=AFTER)
    assert public["chain"]["ok"] is False
    assert any("GW20" in e for e in public["chain"]["errors"])


def test_history_gw8_to_17_detailed_points():
    lock = make_lock()
    weeks, results = history_fixture()
    public = proof_public.build_public_proof(
        [lock], weeks, results, deadlines(), now=BEFORE)
    assert [h["gw"] for h in public["history"]] == list(range(8, 18))
    gw8 = public["history"][0]
    assert gw8["net"] == 58 and gw8["hit"] == 4
    assert gw8["captain"] == 1
    assert len(gw8["players"]) == 15
    assert gw8["players"][0] == {"id": 1, "pts": 1, "mult": 2,
                                  "role": "xi"}
    assert public["season"]["gameweeks_scored"] == 10
    assert public["season"]["net_points"] == sum(
        50 + gw for gw in range(8, 18))
    assert public["first_proof_gw"] == 19


def test_future_result_never_enters_history():
    weeks, results = history_fixture()
    results[19] = {"net": 999, "players": [{"id": 901, "pts": 99,
                                            "mult": 2, "role": "xi"}]}
    public = proof_public.build_public_proof(
        [make_lock()], weeks, results, deadlines(), now=BEFORE)
    assert 19 not in [h["gw"] for h in public["history"]]
    assert_no_sealed_leak(public)


def test_json_export_is_exactly_the_public_view():
    public = proof_public.build_public_proof(
        [make_lock()], *history_fixture(), deadlines(), now=BEFORE)
    assert json.loads(proof_public.public_json(public)) == public


# ---- internal Beat-the-AI hiding --------------------------------------------------

def test_internal_next_section_model_never_contains_picks():
    from ui.ai_page import next_section_model
    lock = make_lock()
    weeks, _ = history_fixture()
    model = next_section_model(deadlines(), weeks, cur=18, locks=[lock],
                               now=BEFORE)
    assert model["state"] == proof_public.LOCKED_SEALED
    assert model["gw"] == 19
    assert model["commitment"]["commitment"] == lock["commitment"]
    text = json.dumps(model)
    for sentinel in ("ab" * 32, "SENTINEL_REASON", "901", "915"):
        assert sentinel not in text
    assert not (proof_public.SEALED_KEYS & set(all_keys(model)))


def test_internal_next_section_awaiting_and_after_deadline():
    from ui.ai_page import next_section_model
    weeks, _ = history_fixture()
    awaiting = next_section_model(deadlines(), weeks, cur=18, locks=[],
                                  now=BEFORE)
    assert awaiting["state"] == proof_public.AWAITING_LOCK
    # After the deadline GW19 is the current week (live section), so the
    # next-section model has nothing sealed left to hide.
    after = next_section_model(deadlines(), weeks, cur=19,
                               locks=[make_lock()], now=AFTER)
    assert after["state"] in ("none", "visible")
    assert after["commitment"] is None


def test_internal_moves_hide_sealed_gameweek():
    from ui.ai_page import visible_moves
    weeks, _ = history_fixture()
    moves = [
        {"gw": 18, "transfers": [(1, 2)], "chip": None},
        {"gw": 19, "transfers": [(901, 902)], "chip": "FH",
         "captain": (901, 902)},
    ]
    visible, hidden = visible_moves(moves, weeks, deadlines(), cur=18,
                                    now=BEFORE)
    assert [m["gw"] for m in visible] == [18]
    assert hidden == [19]
    assert "901" not in json.dumps(visible)
    visible_after, hidden_after = visible_moves(
        moves, weeks, deadlines(), cur=19, now=AFTER)
    assert [m["gw"] for m in visible_after] == [18, 19]
    assert hidden_after == []


def test_visible_and_hidden_gws_fail_closed():
    weeks, _ = history_fixture()
    assert proof_public.hidden_gws(weeks, deadlines(), BEFORE, cur=18) == [19]
    assert proof_public.hidden_gws(weeks, {}, BEFORE, cur=18) == [19]
    assert proof_public.hidden_gws(weeks, deadlines(), AFTER, cur=19) == []
    assert 19 in proof_public.visible_gws(weeks, deadlines(), AFTER, cur=19)


# ---- public routing ---------------------------------------------------------------

def test_is_proof_request():
    from ui.proof_page import is_proof_request
    assert is_proof_request({"proof": "1"})
    assert is_proof_request({"proof": "true"})
    assert is_proof_request({"proof": ["yes"]})
    assert not is_proof_request({})
    assert not is_proof_request({"proof": "0"})
    assert not is_proof_request({"team": "1"})


def test_countdown_text():
    assert proof_public.countdown_text(5 * 3600) == "05:00:00"
    assert proof_public.countdown_text(2 * 86400 + 61) == "2d 00:01:01"
    assert proof_public.countdown_text(0) == "deadline passed"
    assert proof_public.countdown_text(None) == ""


def test_proof_page_renders_sealed_and_revealed_without_leak():
    import pandas as pd
    from streamlit.testing.v1 import AppTest
    def render_public(public, players):
        from ui.proof_page import _render
        _render(public, players)
    players = pd.DataFrame(
        {"web_name": [f"Hist{pid}" for pid in range(1, 16)]
         + ["SENTINEL_PLAYER"] * 15,
         "team_short": ["AAA"] * 30,
         "position": ["MID"] * 30},
        index=list(range(1, 16)) + SENTINEL_IDS)
    weeks, results = history_fixture()
    sealed = proof_public.build_public_proof(
        [make_lock()], weeks, results, deadlines(), now=BEFORE)
    app = AppTest.from_function(render_public, args=(sealed, players),
                                default_timeout=60).run()
    assert not app.exception, app.exception
    rendered = "\n".join(str(el.value) for el in app.markdown)
    assert sealed["focus"]["binding_commitment"]["commitment"] in rendered
    assert "Locked" in rendered and "sealed" in rendered
    for sentinel in ("SENTINEL_PLAYER", "SENTINEL_REASON", "ab" * 32):
        assert sentinel not in rendered
    revealed = proof_public.build_public_proof(
        [make_lock()], weeks, results, deadlines(), now=AFTER)
    app = AppTest.from_function(render_public, args=(revealed, players),
                                default_timeout=60).run()
    assert not app.exception, app.exception
    rendered = "\n".join(str(el.value) for el in app.markdown)
    assert "SENTINEL_PLAYER" in rendered  # picks revealed at the deadline
    assert any("Verified" in str(el.value) for el in app.success)
