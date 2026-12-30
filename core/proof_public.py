"""Public proof view: the single gatekeeper between sealed locks and the world.

Phase 1 (core/proof.py) stores a hash commitment for every gameweek from
GW19 and keeps the picks sealed until the deadline. This module turns the
stored locks, the AI's week records and its scored results into the one
dictionary the public page (ui/proof_page.py) and the JSON export are
allowed to show.

The rule is fail-closed and deliberately boring:

* A gameweek's picks, salt and canonical record are included **only** when
  its FPL deadline is known and has passed. An unknown deadline, a future
  deadline, or a lock whose stored deadline disagrees with the FPL event
  deadline all keep the week sealed.
* Before the deadline a commitment contributes only its hash, version,
  locked-at time, deadline, previous-commitment hash and whether it is the
  binding version. Nothing else about the sealed record is copied into the
  public dictionary, so the UI and the JSON export cannot leak it by
  accident -- they never receive it.
* The deadline itself is the reveal moment. ``revealed_at`` in the database
  is bookkeeping written by the hourly runner and can lag the deadline by
  up to an hour, so this read-only view does not wait for it and never
  writes to the database. The recorded ``revealed_at`` is still reported
  when present, and verification is recomputed live either way.
* History before the proof era (GW8-17) is normal season history: scored
  gameweeks with their detailed points, shown once their deadline has
  passed. It carries no commitments; the chain starts at GW19.

Everything here is framework-free and takes ``now`` explicitly, so the
gating can be unit-tested at exact deadline boundaries.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import config as C
from . import proof

# Public states for the gameweek in focus (and for each proof gameweek).
AWAITING_LOCK = "awaiting_lock"      # deadline ahead, no binding commitment yet
LOCKED_SEALED = "locked_sealed"      # commitment published, picks sealed
REVEALED_VERIFIED = "revealed_verified"  # deadline passed, hash recomputes
REVEALED_FAILED = "revealed_failed"      # deadline passed, hash does NOT recompute
GAP = "gap"                          # deadline passed, no binding commitment

_STATE_LABELS = {
    AWAITING_LOCK: "Awaiting lock",
    LOCKED_SEALED: "Locked \u00b7 sealed",
    REVEALED_VERIFIED: "Revealed \u00b7 verified",
    REVEALED_FAILED: "Revealed \u00b7 verification failed",
    GAP: "Gap \u00b7 no commitment",
}

# Keys that must never appear in the public view of a sealed gameweek.
# Tests scan the whole public dictionary for these (and for the sealed
# values themselves) before the deadline.
SEALED_KEYS = frozenset({
    "salt", "record", "canonical", "canonical_record", "squad", "ids",
    "played_ids", "prev_ids", "xi", "bench", "captain", "vice", "chip",
    "transfers", "buy", "sell", "bank", "bank_tenths", "ft_before",
    "ft_after", "hit", "reason", "info", "order", "is_cap", "is_vice",
})


def state_label(state: str) -> str:
    return _STATE_LABELS.get(state, state)


def _dt(value) -> datetime | None:
    """Best-effort aware-UTC datetime from a stored/FPL timestamp, else None.

    Accepts datetimes, pandas Timestamps (anything with ``to_pydatetime``),
    ISO strings (with a trailing ``Z``) and NaT/None. Naive values are read
    as UTC, matching core.proof.parse_time.
    """
    if value is None:
        return None
    if hasattr(value, "to_pydatetime"):
        try:
            value = value.to_pydatetime()
        except Exception:
            return None
    if isinstance(value, datetime):
        return proof.parse_time(value)
    text = str(value).strip()
    if not text or text.lower() in ("nat", "none", "nan"):
        return None
    try:
        return proof.parse_time(text)
    except (ValueError, TypeError):
        return None


def _iso(value) -> str | None:
    dt = _dt(value)
    return dt.isoformat() if dt is not None else None


def deadline_map(events) -> dict[int, datetime]:
    """{gameweek: deadline} from the model events frame or a plain mapping.

    ``events`` is normally ``out.events`` (a DataFrame with ``id`` and
    ``deadline`` columns); a dict {gw: timestamp} or an iterable of
    {"id": gw, "deadline": ts} rows is accepted too, which keeps this
    module testable without pandas fixtures. Unknown/unparseable deadlines
    are omitted -- an omitted deadline means "sealed", never "revealed".
    """
    out: dict[int, datetime] = {}
    if events is None:
        return out
    rows = None
    if isinstance(events, dict):
        rows = [{"id": gw, "deadline": ts} for gw, ts in events.items()]
    elif hasattr(events, "to_dict") and hasattr(events, "columns"):
        try:
            rows = events.to_dict("records")
        except Exception:
            rows = None
    elif isinstance(events, (list, tuple)):
        rows = list(events)
    for row in rows or []:
        try:
            gw = int(row.get("id"))
        except (TypeError, ValueError, AttributeError):
            continue
        dt = _dt(row.get("deadline"))
        if dt is not None:
            out[gw] = dt
    return out


def is_revealed(gw: int, deadlines: dict[int, datetime], now: datetime) -> bool:
    """True only when the gameweek's deadline is known and has passed."""
    deadline = deadlines.get(int(gw))
    return deadline is not None and _dt(now) >= deadline


def visible_gws(weeks: dict, deadlines: dict[int, datetime], now: datetime,
                cur: int | None = None) -> set[int]:
    """Gameweeks whose picks may be shown to anyone (public or logged in).

    A week is visible when its deadline has passed. ``cur`` -- the latest
    week whose deadline has passed, as computed by the Beat-the-AI page --
    and everything before it are visible even if the events frame is
    briefly unavailable, because ``cur`` is only ever set from a passed
    deadline. Everything after ``cur`` with a future or unknown deadline
    stays hidden: fail closed.
    """
    visible = {int(gw) for gw in (weeks or {}) if is_revealed(gw, deadlines, now)}
    if cur is not None:
        visible |= {int(gw) for gw in (weeks or {}) if int(gw) <= int(cur)}
    return visible


def hidden_gws(weeks: dict, deadlines: dict[int, datetime], now: datetime,
               cur: int | None = None) -> list[int]:
    """Sorted gameweeks that exist but must stay hidden (next-GW picks)."""
    visible = visible_gws(weeks, deadlines, now, cur)
    return sorted(int(gw) for gw in (weeks or {}) if int(gw) not in visible)


def countdown_text(seconds: float | None) -> str:
    """Human countdown: '2d 04:12:33', '04:12:33', or 'deadline passed'."""
    if seconds is None:
        return ""
    total = int(seconds)
    if total <= 0:
        return "deadline passed"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    clock = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{days}d {clock}" if days else clock


def _lock_deadline_ok(lock: dict, deadline: datetime | None) -> bool:
    """The stored deadline must agree with the FPL event deadline.

    A lock that claims an earlier deadline than FPL's must not reveal
    early, and one that claims a later deadline is not the commitment the
    chain promised to reveal at the real deadline. Either way: sealed,
    and flagged, until a human looks at it.
    """
    stored = _dt(lock.get("deadline"))
    return stored is not None and deadline is not None and stored == deadline


def commitment_view(lock: dict, *, binding: bool, deadline: datetime | None,
                    now: datetime) -> dict:
    """One lock row as the public may see it.

    Sealed: hash, version, locked-at, deadline, previous hash, binding
    flag -- and nothing from the record. Revealed (deadline known, passed,
    and matching the stored deadline): the salt, the canonical record text
    exactly as hashed, the parsed record, and a verification result
    recomputed here, live, from those public values.
    """
    gw = int(lock["gw"])
    revealed = is_revealed(gw, {gw: deadline} if deadline else {}, now) \
        and _lock_deadline_ok(lock, deadline)
    view = {
        "gw": gw,
        "version": int(lock.get("version") or 0),
        "binding": bool(binding),
        "commitment": lock.get("commitment"),
        "prev_hash": lock.get("prev_hash"),
        "locked_at": _iso(lock.get("locked_at")),
        "deadline": _iso(deadline) or _iso(lock.get("deadline")),
        "state": LOCKED_SEALED,
    }
    if not revealed:
        if deadline is not None and _dt(now) >= deadline:
            # The real deadline passed but this row cannot be revealed
            # (stored deadline disagrees): say so without showing picks.
            view["state"] = REVEALED_FAILED
            view["verification"] = {
                "ok": False,
                "detail": "stored deadline does not match the FPL deadline; "
                          "record withheld pending review",
            }
        return view
    # Stored locks carry the canonical record as a dict (core.proof);
    # accept a JSON string too, and publish the exact canonical bytes
    # that were hashed so anyone can recompute the commitment.
    raw_record = lock.get("record")
    if isinstance(raw_record, dict):
        record = raw_record
        record_text = proof.canonical_bytes(record).decode("utf-8")
    elif isinstance(raw_record, str):
        record_text = raw_record
        try:
            record = json.loads(record_text)
        except ValueError:
            record = None
    else:
        record, record_text = None, ""
    ok = bool(proof.verify_lock(lock))
    view.update({
        "state": REVEALED_VERIFIED if ok else REVEALED_FAILED,
        "revealed_at": _iso(lock.get("revealed_at")),
        "reveal_time": _iso(deadline),
        "salt": lock.get("salt"),
        "record": record,
        "canonical_record": record_text,
        "verification": {
            "ok": ok,
            "detail": "SHA-256(salt + newline + canonical record + "
                      "newline + previous commitment) recomputed "
                      "from the values above "
                      + ("matches the commitment." if ok else
                         "does NOT match the commitment."),
        },
    })
    return view


def _history_entry(gw: int, rec: dict | None, result: dict | None) -> dict:
    """One scored gameweek as normal season history (detailed points)."""
    result = result or {}
    players = []
    for row in result.get("players") or []:
        try:
            pid = int(row["id"])
        except (KeyError, TypeError, ValueError):
            continue
        players.append({
            "id": pid,
            "pts": int(row.get("pts") or 0),
            "mult": int(row.get("mult") or 0),
            "role": row.get("role"),
        })
    entry = {
        "gw": int(gw),
        "net": result.get("net"),
        "gross": result.get("gross"),
        "hit": int(result.get("hit") or 0),
        "chip": result.get("chip") or (rec or {}).get("chip"),
        "captain": result.get("captain"),
        "captain_was_vice": bool(result.get("captain_was_vice")),
        "autosubs": [[int(a), int(b)] for a, b in result.get("autosubs") or []],
        "players": players,
    }
    if rec:
        # The week is over; its transfers are history, not a leak.
        entry["transfers"] = [[int(a), int(b)]
                               for a, b in rec.get("transfers") or []]
    return entry


def _focus_gw(deadlines, locks_by_gw, now, first_gw):
    """The proof gameweek the page leads with.

    A sealed commitment for the next gameweek leads (that is the hash
    people share before the deadline). Until that lock exists, the most
    recent revealed/gap gameweek leads, so the reveal stays prominent
    after the deadline instead of being replaced by an empty awaiting
    state. Before the first proof deadline, that gameweek leads.
    """
    proof_gws = sorted(gw for gw in set(deadlines) | set(locks_by_gw)
                       if gw >= first_gw)
    future = [gw for gw in proof_gws
              if deadlines.get(gw) is not None and now < deadlines[gw]]
    past = [gw for gw in proof_gws
            if deadlines.get(gw) is not None and now >= deadlines[gw]]
    for gw in future:
        rows = locks_by_gw.get(gw, [])
        if rows and proof.binding_lock(rows, gw) is not None:
            return gw
    if past:
        return past[-1]
    if future:
        return future[0]
    return proof_gws[0] if proof_gws else first_gw


def build_public_proof(locks, weeks, results, events, now=None,
                       first_gw: int | None = None) -> dict:
    """The complete public proof dictionary (page + JSON export).

    ``locks`` are raw proof_locks rows, ``weeks``/``results`` the AI
    league records, ``events`` the FPL events frame (or a deadline
    mapping). Raw sealed values are read only to decide binding/reveal
    and to verify revealed locks; they are never copied into the result
    for a sealed gameweek.
    """
    now = _dt(now) or datetime.now(timezone.utc)
    first_gw = int(first_gw or C.AI_PROOF_FIRST_GW)
    deadlines = deadline_map(events)
    weeks = {int(gw): rec for gw, rec in (weeks or {}).items()}
    results = {int(gw): res for gw, res in (results or {}).items()}

    locks_by_gw: dict[int, list[dict]] = {}
    for lock in locks or []:
        try:
            gw = int(lock["gw"])
        except (KeyError, TypeError, ValueError):
            continue
        if gw >= first_gw:
            locks_by_gw.setdefault(gw, []).append(lock)
    for rows in locks_by_gw.values():
        rows.sort(key=lambda r: int(r.get("version") or 0))

    # Every proof gameweek we know anything about: a deadline, a lock, or
    # (for a missed week) a scored/played record with no commitment.
    proof_gws = sorted(
        {gw for gw in deadlines if gw >= first_gw}
        | set(locks_by_gw)
        | {gw for gw in set(weeks) | set(results) if gw >= first_gw})
    focus = _focus_gw(deadlines, locks_by_gw, now, first_gw)
    # Do not invent future gameweeks beyond the focus week: the page leads
    # with one sealed/awaited week, earlier weeks are revealed or gaps.
    proof_gws = [gw for gw in proof_gws if focus is None or gw <= focus]
    if focus is not None and focus not in proof_gws:
        proof_gws.append(focus)
        proof_gws.sort()

    commitments: list[dict] = []
    week_views: list[dict] = []
    gaps: list[int] = []
    binding_by_gw: dict[int, dict | None] = {}
    for gw in proof_gws:
        rows = locks_by_gw.get(gw, [])
        binding = proof.binding_lock(rows, gw) if rows else None
        binding_by_gw[gw] = binding
        deadline = deadlines.get(gw)
        views = [commitment_view(
            row, binding=binding is not None
            and int(row.get("version") or 0) == int(binding.get("version") or 0),
            deadline=deadline, now=now) for row in rows]
        commitments.extend(views)
        binding_view = next((v for v in views if v["binding"]), None)
        if deadline is not None and now < deadline:
            state = LOCKED_SEALED if binding_view else AWAITING_LOCK
        elif deadline is not None and now >= deadline:
            if binding_view is None:
                state = GAP
                gaps.append(gw)
            else:
                state = binding_view["state"]
                if state == LOCKED_SEALED:  # deadline unknown to the row
                    state = REVEALED_FAILED
        elif binding_view is not None:
            state = LOCKED_SEALED  # deadline unknown: fail closed
        else:
            state = AWAITING_LOCK
        week_views.append({
            "gw": gw,
            "deadline": _iso(deadline),
            "state": state,
            "state_label": state_label(state),
            "binding_version": (binding_view or {}).get("version"),
            "commitments": views,
        })

    focus_view = next((w for w in week_views if w["gw"] == focus), None)
    focus_deadline = deadlines.get(focus) if focus is not None else None
    seconds_left = None
    if focus_deadline is not None:
        seconds_left = max(0.0, (focus_deadline - now).total_seconds())
    focus_binding = None
    if focus_view:
        focus_binding = next(
            (v for v in focus_view["commitments"] if v["binding"]), None)

    # Season history: scored weeks whose deadline has passed (a result can
    # only exist for a finished week; a known future deadline still wins
    # and keeps the week out). Proof-era weeks appear here too once scored,
    # next to their revealed commitment above.
    history = []
    for gw in sorted(results):
        deadline = deadlines.get(gw)
        if deadline is not None and now < deadline:
            continue
        history.append(_history_entry(gw, weeks.get(gw), results[gw]))
    season_net = sum(int(h["net"] or 0) for h in history)

    latest_revealed = None
    for week in week_views:
        binding = next((v for v in week["commitments"] if v["binding"]), None)
        if binding is not None and "record" in binding:
            latest_revealed = week
    chain = _chain_view(locks_by_gw, binding_by_gw, week_views, first_gw)

    return {
        "generated_at": now.isoformat(),
        "first_proof_gw": first_gw,
        "focus": {
            "gw": focus,
            "state": (focus_view or {}).get("state", AWAITING_LOCK),
            "state_label": state_label((focus_view or {}).get("state",
                                                              AWAITING_LOCK)),
            "deadline": _iso(focus_deadline),
            "seconds_to_deadline": seconds_left,
            "countdown": countdown_text(seconds_left),
            "binding_commitment": focus_binding,
            "commitments": (focus_view or {}).get("commitments", []),
        },
        "weeks": week_views,
        "latest_revealed": latest_revealed,
        "commitments": commitments,
        "gaps": gaps,
        "chain": chain,
        "history": history,
        "season": {
            "gameweeks_scored": len(history),
            "net_points": season_net,
            "first_gw": history[0]["gw"] if history else None,
            "last_gw": history[-1]["gw"] if history else None,
        },
        "how_to_verify": (
            "For a revealed gameweek: commitment = SHA-256 of the UTF-8 "
            "bytes of salt + \"\\n\" + canonical_record + \"\\n\" + prev_hash, hex "
            "encoded. The binding commitment of each gameweek is the "
            "prev_hash of the next proof gameweek; the first proof "
            f"gameweek (GW{first_gw}) chains from the genesis value in "
            "its prev_hash. Sealed gameweeks publish only the "
            "commitment hash; the salt and record appear at the deadline."
        ),
    }


def _chain_view(locks_by_gw, binding_by_gw, week_views, first_gw) -> dict:
    """Chain verification as the public may see it.

    Linkage (prev_hash vs the previous binding commitment) is
    checked from published hashes alone, so it is shown even while the
    latest week is sealed. Full hash recomputation is reported only for
    revealed weeks, from their published salt/record -- this function
    never needs a sealed record to produce its output.
    """
    links = []
    errors: list[str] = []
    previous_binding_hash = None
    previous_gw = None
    for week in week_views:
        gw = week["gw"]
        binding = next((v for v in week["commitments"] if v["binding"]), None)
        if binding is None:
            if week["state"] == GAP:
                errors.append(f"GW{gw}: no binding commitment (gap)")
            links.append({"gw": gw, "state": week["state"],
                          "commitment": None, "prev_hash": None,
                          "links_to_previous": None,
                          "verified": None})
            continue
        if previous_binding_hash is None:
            links_to = binding["prev_hash"] == proof.GENESIS_HASH \
                if gw == first_gw else None
            if gw == first_gw and not links_to:
                errors.append(f"GW{gw}: prev_hash is not the genesis "
                              "value")
        else:
            links_to = binding["prev_hash"] == previous_binding_hash
            if not links_to:
                errors.append(
                    f"GW{gw}: prev_hash does not match the GW"
                    f"{previous_gw} binding commitment")
            if previous_gw is not None and gw > previous_gw + 1:
                errors.append(
                    f"GW{previous_gw + 1}-GW{gw - 1}: missing from the chain")
        verified = None
        if binding["state"] in (REVEALED_VERIFIED, REVEALED_FAILED):
            verified = bool((binding.get("verification") or {}).get("ok"))
            if not verified:
                errors.append(f"GW{gw}: revealed record does not recompute "
                              "to the commitment")
        links.append({"gw": gw, "state": week["state"],
                      "commitment": binding["commitment"],
                      "prev_hash": binding["prev_hash"],
                      "links_to_previous": links_to,
                      "verified": verified})
        previous_binding_hash = binding["commitment"]
        previous_gw = gw
    revealed = [link for link in links if link["verified"] is not None]
    return {
        "first_gw": first_gw,
        "links": links,
        "errors": errors,
        "ok": not errors,
        "revealed_verified": sum(1 for link in revealed if link["verified"]),
        "revealed_total": len(revealed),
    }


def public_json(public: dict) -> str:
    """The JSON export: exactly the public dictionary, nothing added."""
    return json.dumps(public, indent=2, sort_keys=True, ensure_ascii=False)
