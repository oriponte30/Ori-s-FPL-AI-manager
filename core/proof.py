"""Proof engine: hash commitments for the AI manager's weekly picks.

The bot's picks stay hidden until the gameweek deadline, like a real
manager's. Before the deadline only a commitment is published:

    commitment = SHA-256(salt + canonical record + previous commitment)

The salt is random per lock, so the commitment alone reveals nothing about
the picks (the squad space is small enough to brute-force without it).
At the deadline the salt and the record are revealed and anyone can
recompute the commitment and check it matches. Commitments chain across
gameweeks, so rewriting an old week breaks every later link. The chain
starts at GW19; earlier weeks have no commitments and are shown as before.

This module is pure logic (no database, no network): canonicalisation,
commitment creation and verification. Storage lives in core.ai_store
(table proof_locks) and the weekly wiring in core.ai_runner.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone

# Bump only with a new canonicalisation; old locks keep their version and
# must stay verifiable forever, so verification dispatches on this field.
SCHEMA_VERSION = 1

# The prev_hash of the first lock in the chain (GW19). A fixed, public,
# nothing-up-my-sleeve value: anyone can recompute it from this string.
GENESIS_HASH = hashlib.sha256(b"ori-fpl-ai-proof:genesis:gw19:schema1").hexdigest()

_CHIPS = {None, "TC", "BB", "FH", "WC"}
_HEX = set("0123456789abcdef")


def _int(value, name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be an integer, got {value!r}")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer, got {value!r}") from None


def _tenths(value, name: str) -> int:
    """Money as integer tenths of £1m (bank 0.30000004 and 0.3 agree)."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a number, got {value!r}")
    try:
        return int(round(float(value) * 10))
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}") from None


def _ids(value, name: str) -> list[int]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list of player ids")
    ids = [_int(v, name) for v in value]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{name} contains duplicate player ids")
    return ids


def _lineup(record: dict, played_ids: list[int]) -> tuple[list[int], list[int], int, int]:
    """(xi, bench, captain, vice) from the record's info dict, order 1..15."""
    info = record.get("info")
    if not isinstance(info, dict) or not info:
        raise ValueError("record has no lineup info")
    rows = []
    for key, value in info.items():
        pid = _int(key, "info player id")
        if not isinstance(value, dict):
            raise ValueError(f"info[{key!r}] must be a dict")
        rows.append((pid, _int(value.get("order"), "order"),
                     bool(value.get("is_cap")), bool(value.get("is_vice"))))
    if sorted(pid for pid, *_ in rows) != sorted(played_ids):
        raise ValueError("lineup info does not match played_ids")
    if sorted(order for _, order, *_ in rows) != list(range(1, 16)):
        raise ValueError("lineup orders must be exactly 1..15")
    rows.sort(key=lambda row: row[1])
    ordered = [pid for pid, *_ in rows]
    captains = [pid for pid, _, cap, _ in rows if cap]
    vices = [pid for pid, _, _, vice in rows if vice]
    if len(captains) != 1 or len(vices) != 1 or captains[0] == vices[0]:
        raise ValueError("record must have exactly one captain and one vice")
    if captains[0] not in ordered[:11] or vices[0] not in ordered[:11]:
        raise ValueError("captain and vice must be in the starting XI")
    return ordered[:11], ordered[11:], captains[0], vices[0]


def canonical_record(record: dict) -> dict:
    """The exact, stable form of a week record that a commitment binds.

    Deterministic regardless of dict key order, int-vs-str ids (JSON
    round-trips turn int keys into strings) or float noise in money:
    squad/played ids are sorted sets, lineup and bench keep their order,
    money is integer tenths. The reason is bound too, so a fallback or
    carried-over week can never be re-labelled after the fact.
    """
    if not isinstance(record, dict):
        raise ValueError("week record must be a dict")
    gw = _int(record.get("gw"), "gw")
    ids = sorted(_ids(record.get("ids"), "ids"))
    played = sorted(_ids(record.get("played_ids") or record.get("ids"), "played_ids"))
    if len(ids) != 15 or len(played) != 15:
        raise ValueError("a week record must have 15 squad and 15 played ids")
    xi, bench, captain, vice = _lineup(record, played)
    chip = record.get("chip")
    if chip not in _CHIPS:
        raise ValueError(f"unknown chip {chip!r}")
    transfers = []
    for pair in record.get("transfers") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"transfer must be an [out, in] pair, got {pair!r}")
        transfers.append([_int(pair[0], "transfer out"), _int(pair[1], "transfer in")])
    buy = {}
    for key, value in (record.get("buy") or {}).items():
        pid = _int(key, "buy player id")
        if pid not in ids and pid not in played:
            raise ValueError(f"buy price for player {pid} who is not in the squad")
        buy[str(pid)] = _tenths(value, "buy price")
    prev_ids = record.get("prev_ids")
    return {
        "schema": SCHEMA_VERSION,
        "gw": gw,
        "ids": ids,
        "played_ids": played,
        "xi": xi,
        "bench": bench,
        "captain": captain,
        "vice": vice,
        "chip": chip,
        "transfers": transfers,
        "hit": _int(record.get("hit") or 0, "hit"),
        "ft_before": _int(record.get("ft_before"), "ft_before"),
        "ft_after": _int(record.get("ft_after"), "ft_after"),
        "bank_tenths": _tenths(record.get("bank"), "bank"),
        "buy_tenths": buy,
        "prev_ids": sorted(_ids(prev_ids, "prev_ids")) if prev_ids else None,
        "auto": bool(record.get("auto")),
        "reason": str(record.get("reason") or ""),
        "start": bool(record.get("start")),
    }


def canonical_bytes(canonical: dict) -> bytes:
    """Canonical JSON bytes: sorted keys, no insignificant whitespace."""
    return json.dumps(canonical, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime):
        raise ValueError(f"{name} must be a datetime, got {value!r}")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value, "time").isoformat()


def parse_time(value) -> datetime:
    """Parse a stored ISO timestamp (accepts a trailing Z) as UTC."""
    if isinstance(value, datetime):
        return _utc(value, "time")
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return _utc(datetime.fromisoformat(text), "time")


def _check_hex(value, name: str) -> str:
    text = str(value or "").lower()
    if len(text) != 64 or any(c not in _HEX for c in text):
        raise ValueError(f"{name} must be 64 hex characters")
    return text


def new_salt() -> str:
    """A fresh random salt. Kept sealed until the deadline reveal."""
    return secrets.token_hex(32)


def commitment_for(canonical: dict, salt: str, prev_hash: str) -> str:
    """SHA-256(salt + canonical record + previous commitment)."""
    payload = (_check_hex(salt, "salt").encode("ascii") + b"\n"
               + canonical_bytes(canonical) + b"\n"
               + _check_hex(prev_hash, "prev_hash").encode("ascii"))
    return hashlib.sha256(payload).hexdigest()


def create_lock(record: dict, deadline: datetime, prev_hash: str,
                now: datetime | None = None, version: int = 1,
                salt: str | None = None) -> dict:
    """Seal a week record into a lock. Only ever before the deadline:
    a commitment created after it would prove nothing, so it is refused
    rather than backdated."""
    now = _utc(now or datetime.now(timezone.utc), "now")
    deadline = _utc(deadline, "deadline")
    if now >= deadline:
        raise ValueError("cannot create a proof lock at or after the deadline")
    if _int(version, "version") < 1:
        raise ValueError("version must be >= 1")
    canonical = canonical_record(record)
    salt = _check_hex(salt, "salt") if salt else new_salt()
    return {
        "gw": canonical["gw"],
        "version": int(version),
        "schema_version": SCHEMA_VERSION,
        "commitment": commitment_for(canonical, salt, prev_hash),
        "prev_hash": _check_hex(prev_hash, "prev_hash"),
        "locked_at": _iso(now),
        "deadline": _iso(deadline),
        "revealed_at": None,
        "salt": salt,
        "record": canonical,
    }


def verify_record(record: dict, salt: str, prev_hash: str, commitment: str) -> bool:
    """Recompute a commitment from a week record; constant-time compare."""
    try:
        expected = commitment_for(canonical_record(record), salt, prev_hash)
    except (ValueError, TypeError, AttributeError):
        return False
    return hmac.compare_digest(expected, str(commitment or "").lower())


def verify_lock(lock: dict) -> bool:
    """A lock is valid only if its commitment recomputes from the sealed
    record, it was locked strictly before its deadline, and any reveal
    happened at or after the deadline. Malformed locks simply fail."""
    try:
        if int(lock.get("schema_version")) != SCHEMA_VERSION:
            return False
        canonical = lock["record"]
        if canonical.get("schema") != SCHEMA_VERSION:
            return False
        if int(canonical.get("gw")) != int(lock.get("gw")):
            return False
        # Re-canonicalising the revealed record must be a fixed point, so a
        # record edited into a non-canonical form cannot verify either.
        if canonical_record(_record_from_canonical(canonical)) != canonical:
            return False
        expected = commitment_for(canonical, lock["salt"], lock["prev_hash"])
        if not hmac.compare_digest(expected, str(lock.get("commitment") or "").lower()):
            return False
        locked_at = parse_time(lock["locked_at"])
        deadline = parse_time(lock["deadline"])
        if locked_at >= deadline:
            return False
        revealed_at = lock.get("revealed_at")
        if revealed_at and parse_time(revealed_at) < deadline:
            return False
        return True
    except (ValueError, TypeError, AttributeError, KeyError):
        return False


def _record_from_canonical(canonical: dict) -> dict:
    ordered = list(canonical["xi"]) + list(canonical["bench"])
    return {
        "gw": canonical["gw"],
        "ids": list(canonical["ids"]),
        "played_ids": list(canonical["played_ids"]),
        "info": {pid: {"order": i + 1, "is_cap": pid == canonical["captain"],
                       "is_vice": pid == canonical["vice"]}
                 for i, pid in enumerate(ordered)},
        "chip": canonical["chip"],
        "transfers": [list(pair) for pair in canonical["transfers"]],
        "hit": canonical["hit"],
        "ft_before": canonical["ft_before"],
        "ft_after": canonical["ft_after"],
        "bank": canonical["bank_tenths"] / 10,
        "buy": {pid: tenths / 10 for pid, tenths in canonical["buy_tenths"].items()},
        "prev_ids": canonical["prev_ids"],
        "auto": canonical["auto"],
        "reason": canonical.get("reason", ""),
        "start": canonical["start"],
    }


def binding_lock(locks: list[dict], gw: int) -> dict | None:
    """The binding version for a gameweek: the latest version locked
    strictly before its deadline. Earlier versions stay visible as
    history but never bind."""
    candidates = []
    for lock in locks:
        if int(lock.get("gw") or 0) != int(gw):
            continue
        try:
            if parse_time(lock["locked_at"]) < parse_time(lock["deadline"]):
                candidates.append(lock)
        except (ValueError, TypeError, KeyError):
            continue
    return max(candidates, key=lambda lock: int(lock["version"]), default=None)


def binding_locks(locks: list[dict]) -> dict[int, dict]:
    out = {}
    for gw in sorted({int(lock["gw"]) for lock in locks if lock.get("gw") is not None}):
        lock = binding_lock(locks, gw)
        if lock is not None:
            out[gw] = lock
    return out


def verify_chain(locks: list[dict], first_gw: int = 19) -> dict:
    """Verify every lock and the hash chain between binding versions.

    Returns {ok, errors, gaps, binding}. A missing gameweek is reported
    as a gap, not hidden: the chain still links across it, but nobody
    should pretend that week was ever committed."""
    errors, gaps = [], []
    by_gw: dict[int, list[dict]] = {}
    for lock in locks:
        by_gw.setdefault(int(lock.get("gw") or 0), []).append(lock)
        if not verify_lock(lock):
            errors.append(f"GW{lock.get('gw')} v{lock.get('version')} fails verification")
    for gw, versions in sorted(by_gw.items()):
        numbers = sorted(int(lock.get("version") or 0) for lock in versions)
        if numbers != list(range(1, len(versions) + 1)):
            errors.append(f"GW{gw} versions are {numbers}, expected 1..{len(versions)}")
        locked = [parse_time(lock["locked_at"])
                  for lock in sorted(versions, key=lambda item: int(item["version"]))
                  if lock.get("locked_at")]
        if locked != sorted(locked):
            errors.append(f"GW{gw} versions were not locked in version order")
    binding = binding_locks(locks)
    prev_hash = GENESIS_HASH
    for gw in sorted(binding):
        if binding[gw].get("prev_hash") != prev_hash:
            errors.append(f"GW{gw} prev_hash does not match the previous commitment")
        prev_hash = binding[gw].get("commitment")
    if binding:
        gaps = [gw for gw in range(first_gw, max(binding) + 1) if gw not in binding]
    return {"ok": not errors, "errors": errors, "gaps": gaps,
            "binding": {gw: lock["commitment"] for gw, lock in sorted(binding.items())}}


def is_reveal_due(lock: dict, now: datetime | None = None) -> bool:
    now = _utc(now or datetime.now(timezone.utc), "now")
    return now >= parse_time(lock["deadline"])


def public_view(lock: dict, now: datetime | None = None, binding: bool = False) -> dict:
    """What anyone may see. Before the deadline: the commitment and its
    timestamp only — no salt, no record, no picks. At/after the deadline
    (and once revealed) the salt and record are included with the
    verification result, so anyone can recompute the commitment."""
    now = _utc(now or datetime.now(timezone.utc), "now")
    revealed = bool(lock.get("revealed_at")) and now >= parse_time(lock["deadline"])
    view = {
        "gw": int(lock["gw"]),
        "version": int(lock["version"]),
        "binding": bool(binding),
        "schema_version": int(lock["schema_version"]),
        "commitment": lock["commitment"],
        "prev_hash": lock["prev_hash"],
        "locked_at": lock["locked_at"],
        "deadline": lock["deadline"],
        "revealed": revealed,
        "revealed_at": lock.get("revealed_at") if revealed else None,
    }
    if revealed:
        view["salt"] = lock["salt"]
        view["record"] = lock["record"]
        view["verified"] = verify_lock(lock)
    return view
