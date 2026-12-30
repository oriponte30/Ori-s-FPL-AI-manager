"""Proof engine: canonicalisation, commitments, chain, storage, runner hooks."""
import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from core import ai_runner, ai_store, proof

DEADLINE = datetime(2027, 1, 1, 18, 30, tzinfo=timezone.utc)  # GW19, 20:30 IST
BEFORE = DEADLINE - timedelta(hours=5)


def make_record(gw=19, **overrides):
    ids = list(range(1, 16))
    record = {
        "gw": gw,
        "ids": list(ids),
        "played_ids": list(ids),
        "info": {pid: {"order": pid, "is_cap": pid == 1, "is_vice": pid == 2}
                 for pid in ids},
        "bank": 0.3,
        "buy": {pid: 5.0 for pid in ids},
        "ft_before": 1,
        "ft_after": 1,
        "chip": None,
        "transfers": [],
        "hit": 0,
        "reason": "test",
        "auto": False,
        "start": False,
    }
    record.update(overrides)
    return record


def make_lock(record=None, now=BEFORE, deadline=DEADLINE, prev=proof.GENESIS_HASH, **kw):
    return proof.create_lock(record or make_record(), deadline, prev, now=now, **kw)


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("FPL_AUTH_DB", str(tmp_path / "proof.db"))
    ai_store.init_tables()
    return ai_store


# --- canonicalisation ---------------------------------------------------------

def test_canonical_record_binds_every_pick_and_number():
    canonical = proof.canonical_record(make_record())
    assert canonical["schema"] == proof.SCHEMA_VERSION
    assert canonical["gw"] == 19
    assert canonical["ids"] == list(range(1, 16))
    assert canonical["played_ids"] == list(range(1, 16))
    assert canonical["xi"] == list(range(1, 12))
    assert canonical["bench"] == [12, 13, 14, 15]
    assert canonical["captain"] == 1 and canonical["vice"] == 2
    assert canonical["bank_tenths"] == 3
    assert canonical["buy_tenths"] == {str(pid): 50 for pid in range(1, 16)}
    assert canonical["reason"] == "test"  # bound, so fallbacks stay honest


def test_canonicalisation_is_stable_across_key_order_and_json_round_trip():
    record = make_record(transfers=[[16, 3]], hit=4, chip="TC")
    shuffled = json.loads(json.dumps(record))  # int keys become strings
    shuffled["ids"] = list(reversed(shuffled["ids"]))
    shuffled["played_ids"] = list(reversed(shuffled["played_ids"]))
    shuffled["bank"] = 0.30000000000000004
    assert proof.canonical_record(shuffled) == proof.canonical_record(record)
    assert (proof.canonical_bytes(proof.canonical_record(shuffled))
            == proof.canonical_bytes(proof.canonical_record(record)))


def test_lineup_and_bench_order_are_bound_not_sorted():
    record = make_record()
    record["info"][12]["order"], record["info"][15]["order"] = 15, 12
    assert proof.canonical_record(record)["bench"] == [15, 13, 14, 12]


def test_free_hit_binds_played_ids_and_the_squad_it_reverts_to():
    played = list(range(101, 116))
    record = make_record(chip="FH", played_ids=played, prev_ids=list(range(1, 16)),
                         info={pid: {"order": i + 1, "is_cap": i == 0,
                                     "is_vice": i == 1}
                               for i, pid in enumerate(played)},
                         buy={pid: 4.5 for pid in played})
    canonical = proof.canonical_record(record)
    assert canonical["played_ids"] == played
    assert canonical["ids"] == list(range(1, 16))
    assert canonical["prev_ids"] == list(range(1, 16))
    assert canonical["chip"] == "FH"


@pytest.mark.parametrize("broken", [
    {"ids": list(range(1, 15))},
    {"chip": "XX"},
    {"info": {}},
    {"buy": {999: 5.0}},
    {"transfers": [[1]]},
])
def test_canonical_record_rejects_malformed_records(broken):
    with pytest.raises(ValueError):
        proof.canonical_record(make_record(**broken))


def test_canonical_record_rejects_two_captains():
    record = make_record()
    record["info"][3]["is_cap"] = True
    with pytest.raises(ValueError):
        proof.canonical_record(record)


# --- commitments --------------------------------------------------------------

def test_lock_verifies_and_binds_the_genesis_hash():
    lock = make_lock()
    assert lock["prev_hash"] == proof.GENESIS_HASH
    assert lock["schema_version"] == proof.SCHEMA_VERSION
    assert lock["revealed_at"] is None
    assert proof.verify_lock(lock)
    assert proof.verify_record(make_record(), lock["salt"],
                               lock["prev_hash"], lock["commitment"])


def test_same_picks_with_a_different_salt_give_a_different_commitment():
    first, second = make_lock(), make_lock()
    assert first["salt"] != second["salt"]
    assert first["commitment"] != second["commitment"]
    assert proof.verify_lock(first) and proof.verify_lock(second)


@pytest.mark.parametrize("field,value", [
    ("captain", 3), ("vice", 4), ("chip", "BB"), ("hit", 4),
    ("ft_before", 2), ("ft_after", 0), ("bank_tenths", 4),
    ("auto", True), ("start", True), ("gw", 20), ("reason", "rewritten"),
    ("transfers", [[16, 3]]), ("prev_ids", list(range(1, 16))),
])
def test_tampering_with_any_bound_field_fails_verification(field, value):
    lock = make_lock()
    tampered = copy.deepcopy(lock)
    tampered["record"][field] = value
    assert not proof.verify_lock(tampered)


def test_tampering_with_squad_lineup_bench_buy_salt_or_prev_fails():
    lock = make_lock()
    for mutate in (
        lambda r: r["record"].update(ids=list(range(2, 17))),
        lambda r: r["record"].update(played_ids=list(range(2, 17))),
        lambda r: r["record"]["xi"].reverse(),
        lambda r: r["record"]["bench"].reverse(),
        lambda r: r["record"]["buy_tenths"].update({"1": 51}),
        lambda r: r.update(salt=proof.new_salt()),
        lambda r: r.update(prev_hash=proof.new_salt()),
        lambda r: r.update(commitment=proof.new_salt()),
        lambda r: r.update(schema_version=999),
    ):
        tampered = copy.deepcopy(lock)
        mutate(tampered)
        assert not proof.verify_lock(tampered)


def test_lock_cannot_be_created_at_or_after_the_deadline():
    with pytest.raises(ValueError):
        make_lock(now=DEADLINE)
    with pytest.raises(ValueError):
        make_lock(now=DEADLINE + timedelta(seconds=1))
    assert proof.verify_lock(make_lock(now=DEADLINE - timedelta(seconds=1)))


def test_public_view_before_deadline_reveals_no_picks_or_salt():
    lock = make_lock()
    view = proof.public_view(lock, now=BEFORE, binding=True)
    assert view["commitment"] == lock["commitment"]
    assert view["locked_at"] == lock["locked_at"]
    assert view["revealed"] is False and view["binding"] is True
    assert "salt" not in view and "record" not in view
    assert lock["salt"] not in json.dumps(view)


def test_public_view_after_reveal_includes_salt_record_and_verification():
    lock = make_lock()
    lock["revealed_at"] = DEADLINE.isoformat()
    view = proof.public_view(lock, now=DEADLINE)
    assert view["revealed"] is True and view["verified"] is True
    assert view["salt"] == lock["salt"]
    assert view["record"]["captain"] == 1
    # Even a (bogus) early revealed_at must not expose picks early.
    early = proof.public_view(lock, now=BEFORE)
    assert early["revealed"] is False and "record" not in early


def test_reveal_is_due_only_at_or_after_the_deadline():
    lock = make_lock()
    assert not proof.is_reveal_due(lock, DEADLINE - timedelta(seconds=1))
    assert proof.is_reveal_due(lock, DEADLINE)


# --- storage: versions, chain, reveal, insert-only ----------------------------

def test_store_locks_idempotently_and_versions_a_changed_decision(store):
    lock, created = store.lock_proof(make_record(), DEADLINE, now=BEFORE)
    assert created and lock["version"] == 1
    assert lock["prev_hash"] == proof.GENESIS_HASH
    again, created = store.lock_proof(make_record(), DEADLINE,
                                      now=BEFORE + timedelta(hours=1))
    assert not created and again["commitment"] == lock["commitment"]
    changed = make_record()
    changed["info"][1]["is_cap"], changed["info"][3]["is_cap"] = False, True
    v2, created = store.lock_proof(changed, DEADLINE,
                                   now=BEFORE + timedelta(hours=2))
    assert created and v2["version"] == 2
    locks = store.load_proof_locks(19)
    assert [item["version"] for item in locks] == [1, 2]  # history stays visible
    assert store.binding_proof_lock(19)["commitment"] == v2["commitment"]
    assert proof.verify_chain(locks)["ok"]


def test_store_chains_each_week_to_the_previous_binding_commitment(store):
    gw19, _ = store.lock_proof(make_record(19), DEADLINE, now=BEFORE)
    deadline20 = DEADLINE + timedelta(days=7)
    gw20, _ = store.lock_proof(make_record(20), deadline20,
                               now=DEADLINE + timedelta(days=1))
    assert gw20["prev_hash"] == gw19["commitment"]
    result = proof.verify_chain(store.load_proof_locks())
    assert result["ok"] and result["gaps"] == []
    assert result["binding"][20] == gw20["commitment"]


def test_reveal_happens_once_and_only_after_the_deadline(store):
    store.lock_proof(make_record(), DEADLINE, now=BEFORE)
    assert store.reveal_due_proof_locks(BEFORE) == []
    assert store.binding_proof_lock(19)["revealed_at"] is None
    revealed = store.reveal_due_proof_locks(DEADLINE)
    assert len(revealed) == 1 and proof.verify_lock(revealed[0])
    assert store.reveal_due_proof_locks(DEADLINE + timedelta(days=1)) == []
    assert store.binding_proof_lock(19)["revealed_at"] == DEADLINE.isoformat()


def test_clear_all_never_wipes_proof_locks(store):
    lock, _ = store.lock_proof(make_record(), DEADLINE, now=BEFORE)
    store.save_week(19, make_record())
    store.clear_all()
    assert store.all_weeks() == {}
    locks = store.load_proof_locks()
    assert [item["commitment"] for item in locks] == [lock["commitment"]]


def test_lock_after_the_deadline_is_refused_by_the_store(store):
    with pytest.raises(ValueError):
        store.lock_proof(make_record(), DEADLINE, now=DEADLINE)
    assert store.load_proof_locks() == []


def test_verify_chain_reports_a_missing_week_as_a_gap(store):
    deadline20 = DEADLINE + timedelta(days=7)
    gw20, _ = store.lock_proof(make_record(20), deadline20, now=BEFORE)
    assert gw20["prev_hash"] == proof.GENESIS_HASH  # GW19 was never locked
    result = proof.verify_chain(store.load_proof_locks())
    assert result["ok"] and result["gaps"] == [19]


def test_verify_chain_detects_a_rewritten_previous_week(store):
    store.lock_proof(make_record(19), DEADLINE, now=BEFORE)
    deadline20 = DEADLINE + timedelta(days=7)
    store.lock_proof(make_record(20), deadline20, now=DEADLINE)
    locks = store.load_proof_locks()
    locks[0]["record"]["captain"] = 3  # rewrite history after the fact
    result = proof.verify_chain(locks)
    assert not result["ok"] and result["errors"]


# --- runner hooks -------------------------------------------------------------

def test_runner_lock_hook_seals_and_logs_the_commitment(store):
    log = []
    ai_runner._proof_lock(make_record(), DEADLINE, BEFORE, log)
    lock = store.binding_proof_lock(19)
    assert lock is not None and proof.verify_lock(lock)
    assert lock["commitment"] in log[0] and "locked" in log[0]


def test_runner_lock_hook_skips_weeks_before_the_chain_start(store):
    log = []
    ai_runner._proof_lock(make_record(18), DEADLINE, BEFORE, log)
    assert log == [] and store.load_proof_locks() == []


def test_runner_lock_failure_is_loud_and_alerts_near_the_deadline(store):
    log = []
    ai_runner._proof_lock(make_record(), DEADLINE, DEADLINE, log)
    assert any("NO proof lock exists" in line for line in log)
    assert any("ALERT" in line for line in log)
    assert store.load_proof_locks() == []


def test_runner_reveal_hook_logs_verified_reveals(store):
    store.lock_proof(make_record(), DEADLINE, now=BEFORE)
    log = []
    ai_runner._proof_reveal(BEFORE, log)
    assert log == []
    ai_runner._proof_reveal(DEADLINE, log)
    assert len(log) == 1 and "revealed" in log[0] and "True" in log[0]


def test_runner_gap_hook_reports_a_missing_lock(store):
    log = []
    ai_runner._proof_gap(19, log)
    assert len(log) == 1 and "gap" in log[0]
    ai_runner._proof_gap(18, log)
    assert len(log) == 1
