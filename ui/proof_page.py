"""\U0001f512 Public proof page: the shareable face of the Beat-the-AI bot.

Reached as ``?proof=1`` and rendered by app.py **before** the sign-in gate,
so anyone can open it without an account. The page is read-only: it never
runs the AI cycle, writes nothing except an anonymous proof-view count and never touches session
state beyond the shared theme CSS app.py already applied.

Everything shown comes from core.proof_public.build_public_proof -- the
single gatekeeper that decides what is public. This module only formats
that dictionary (plus public FPL player names); raw locks and raw week
records never reach the rendering code, so a sealed gameweek's picks, salt
and record cannot appear in the page, its download, or its payload.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from core import ai_store, auth as auth_core, config as C, proof_public, retention
from . import data, rank_display
from .components import esc, section_head, stat_tiles

ISRAEL = ZoneInfo("Asia/Jerusalem")

_PROOF_CSS = """<style>
.pf-hero{border-radius:18px;padding:22px 20px;margin:6px 0 14px;color:#fff;
 background:linear-gradient(135deg,#37003c 0%,#5b0a63 55%,#00a651 130%)}
.pf-hero h1{margin:0 0 6px;font-size:30px;line-height:1.15;color:#fff}
.pf-hero p{margin:0;font-size:15px;opacity:.92;max-width:640px}
.pf-state{display:inline-block;padding:4px 12px;border-radius:999px;
 font-weight:700;font-size:13px;margin:2px 0 10px;background:#eef2f6;color:#243447}
.pf-state.sealed{background:#fff3cd;color:#7a5b00}
.pf-state.verified{background:#d7f5e3;color:#0b6b3a}
.pf-state.failed,.pf-state.gap{background:#fde2e2;color:#8c1d1d}
.pf-state.awaiting{background:#e7eefc;color:#274b8f}
.pf-hash{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
 font-size:13px;word-break:break-all;background:#f6f8fa;border:1px solid #dfe6ee;
 border-radius:10px;padding:10px 12px;margin:6px 0}
.pf-meta{font-size:13px;color:#5b6b7c;margin:4px 0}
.pf-card{border:1px solid #dfe6ee;border-radius:14px;padding:14px 16px;margin:10px 0}
.pf-row{display:flex;justify-content:space-between;gap:12px;padding:5px 0;
 border-bottom:1px solid #eef2f6;font-size:15px}
.pf-row:last-child{border-bottom:none}
.pf-row .who{font-weight:600}
.pf-row .sub{color:#5b6b7c;font-size:13px}
.pf-badge{display:inline-block;min-width:20px;text-align:center;border-radius:6px;
 padding:0 5px;margin-left:6px;background:#37003c;color:#fff;font-size:12px;font-weight:700}
.pf-badge.vice{background:#6b7a89}
.pf-foot{font-size:12.5px;color:#7a8794;margin-top:14px}
@media (max-width:640px){.pf-hero h1{font-size:24px}.pf-hero{padding:18px 16px}}
</style>"""

_STATE_CLASS = {
    proof_public.LOCKED_SEALED: "sealed",
    proof_public.REVEALED_VERIFIED: "verified",
    proof_public.REVEALED_FAILED: "failed",
    proof_public.GAP: "gap",
    proof_public.AWAITING_LOCK: "awaiting",
}
_STATE_ICON = {
    proof_public.LOCKED_SEALED: "\U0001f512",
    proof_public.REVEALED_VERIFIED: "\u2705",
    proof_public.REVEALED_FAILED: "\u26a0\ufe0f",
    proof_public.GAP: "\u26a0\ufe0f",
    proof_public.AWAITING_LOCK: "\u23f3",
}


def is_proof_request(params) -> bool:
    """True for ?proof=1 (also true/yes, any case). Pure, for tests."""
    try:
        value = params.get("proof")
    except AttributeError:
        return False
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    return str(value or "").strip().lower() in ("1", "true", "yes")


def _fmt_time(iso: str | None) -> str:
    """'1 Jan 2027, 20:30 Israel time (18:30 UTC)' from an ISO timestamp."""
    if not iso:
        return "not published yet"
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return str(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(ISRAEL)
    return (f"{local:%-d %b %Y, %H:%M} Israel time "
            f"({dt.astimezone(timezone.utc):%H:%M} UTC)")


def _player_name(players, pid) -> str:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return "?"
    if players is not None and pid in players.index:
        return str(players.at[pid, "web_name"])
    return f"Player {pid}"


def _player_sub(players, pid) -> str:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return ""
    if players is not None and pid in players.index:
        row = players.loc[pid]
        return f"{row.get('team_short', '')} \u00b7 {row.get('position', '')}"
    return ""


def _state_pill(state: str, label: str) -> str:
    cls = _STATE_CLASS.get(state, "awaiting")
    icon = _STATE_ICON.get(state, "")
    return (f"<span class='pf-state {cls}'>{icon} {esc(label)}</span>")


def _commitment_html(view: dict) -> str:
    binding = " \u00b7 <b>binding</b>" if view.get("binding") else ""
    return (
        f"<div class='pf-meta'>GW{view['gw']} \u00b7 version "
        f"{view['version']}{binding} \u00b7 locked "
        f"{esc(_fmt_time(view.get('locked_at')))}</div>"
        f"<div class='pf-hash'>{esc(view.get('commitment') or '')}</div>")


def _revealed_picks_html(players, record: dict) -> str:
    """Squad / XI / bench / captain / vice / transfers / chip, revealed."""
    if not record:
        return ""
    captain, vice = record.get("captain"), record.get("vice")
    xi = list(record.get("xi") or [])
    bench = list(record.get("bench") or [])
    squad = list(record.get("played_ids") or (xi + bench))

    def row(pid, note):
        badge = ""
        if pid == captain:
            badge = "<span class='pf-badge'>C</span>"
        elif pid == vice:
            badge = "<span class='pf-badge vice'>V</span>"
        sub = _player_sub(players, pid)
        return (f"<div class='pf-row'><div><span class='who'>"
                f"{esc(_player_name(players, pid))}</span>{badge}"
                f"<div class='sub'>{esc(sub)}</div></div>"
                f"<div class='sub'>{esc(note)}</div></div>")

    parts = ["<div class='pf-card'>"]
    chip = record.get("chip")
    if chip:
        parts.append(f"<div class='pf-meta'>Chip: <b>"
                     f"{esc(C.CHIP_NAMES.get(chip, chip))}</b>"
                     + (" \u2014 the squad below is the one-week Free Hit "
                        "team that was played." if chip == "FH" else "")
                     + "</div>")
    parts.append("<div class='pf-meta'><b>Starting XI</b></div>")
    parts += [row(pid, "XI") for pid in xi]
    if bench:
        parts.append("<div class='pf-meta'><b>Bench</b> (in order)</div>")
        parts += [row(pid, f"bench {i}") for i, pid in enumerate(bench, 1)]
    rest = [pid for pid in squad if pid not in xi and pid not in bench]
    if rest:
        parts.append("<div class='pf-meta'><b>Rest of squad</b></div>")
        parts += [row(pid, "squad") for pid in rest]
    transfers = record.get("transfers") or []
    parts.append("<div class='pf-meta'><b>Transfers</b></div>")
    if transfers:
        for out_id, in_id in transfers:
            parts.append(
                f"<div class='pf-row'><div>{esc(_player_name(players, out_id))}"
                f" \u2192 <span class='who'>{esc(_player_name(players, in_id))}"
                f"</span></div></div>")
    else:
        parts.append("<div class='pf-meta'>No transfers this gameweek.</div>")
    if record.get("hit"):
        parts.append(f"<div class='pf-meta'>Transfer hit: "
                     f"\u2212{int(record['hit'])} points.</div>")
    parts.append("</div>")
    return "".join(parts)


def _focus_section(public: dict, players) -> None:
    focus = public["focus"]
    gw, state = focus["gw"], focus["state"]
    section_head("\U0001f512", f"Gameweek {gw} commitment",
                 f"deadline {_fmt_time(focus.get('deadline'))}")
    st.markdown(_state_pill(state, focus["state_label"]),
                unsafe_allow_html=True)
    binding = focus.get("binding_commitment")
    if state == proof_public.AWAITING_LOCK:
        st.markdown(
            "<div class='pf-card'>No commitment has been published for "
            f"GW{gw} yet. The bot locks its picks before the deadline; "
            "the hash will appear here the moment it does, and the picks "
            "themselves stay hidden until the deadline \u2014 like a real "
            "manager's team.</div>", unsafe_allow_html=True)
    elif state == proof_public.GAP:
        st.markdown(
            "<div class='pf-card'>No binding commitment was published "
            f"for GW{gw} before its deadline. This week is a gap in the "
            "proof chain and is shown as one \u2014 it is not back-filled "
            "after the deadline.</div>", unsafe_allow_html=True)
    if binding is not None:
        st.markdown(_commitment_html(binding), unsafe_allow_html=True)
        if state == proof_public.LOCKED_SEALED:
            st.caption(
                "This hash was published before the deadline and binds "
                "the exact squad, XI, bench order, captain, vice, "
                "transfers and chip. The picks, salt and record are "
                "sealed until the deadline, then revealed here so anyone "
                "can recompute the hash.")
    others = [v for v in focus.get("commitments") or [] if not v["binding"]]
    if others:
        with st.expander(f"All GW{gw} commitment versions "
                         f"({len(focus['commitments'])})"):
            for view in focus["commitments"]:
                st.markdown(_commitment_html(view), unsafe_allow_html=True)
            st.caption("If the decision changed before the deadline, each "
                       "version was committed in turn. The latest version "
                       "locked before the deadline is the binding one; "
                       "earlier versions stay visible and are never "
                       "rewritten.")
    if binding is not None and "record" in binding:
        ok = (binding.get("verification") or {}).get("ok")
        if ok:
            st.success("Verified: the revealed salt and record recompute "
                       "to the commitment published before the deadline.")
        else:
            st.error("Verification failed: the revealed record does not "
                     "recompute to the published commitment. Treat this "
                     "week's picks as unproven.")
        st.markdown(_revealed_picks_html(players, binding.get("record")),
                    unsafe_allow_html=True)
        with st.expander("Salt, canonical record and how to verify"):
            st.markdown("**Salt**")
            st.code(binding.get("salt") or "", language=None)
            st.markdown("**Previous commitment**")
            st.code(binding.get("prev_hash") or "", language=None)
            st.markdown("**Canonical record** (exactly as hashed)")
            st.code(binding.get("canonical_record") or "", language="json")
            st.caption(public["how_to_verify"])
        reason = (binding.get("record") or {}).get("reason")
        if reason:
            with st.expander("Why the bot picked this team"):
                st.markdown(str(reason))


def _revealed_weeks_section(public: dict, players) -> None:
    """Earlier proof weeks, revealed: picks + verification, in expanders.

    The focus week is rendered in full above; this is the revealed
    history behind it (also what a visitor sees while the next week is
    sealed). Only weeks whose binding record is already public appear.
    """
    focus_gw = public["focus"]["gw"]
    revealed = []
    for week in public["weeks"]:
        if week["gw"] == focus_gw:
            continue
        binding = next((v for v in week["commitments"] if v["binding"]),
                       None)
        if binding is not None and "record" in binding:
            revealed.append((week, binding))
    if not revealed:
        return
    section_head("\U0001f513", "Revealed proof weeks",
                 "picks published at each deadline, hash verified live")
    for week, binding in reversed(revealed):
        ok = (binding.get("verification") or {}).get("ok")
        title = (f"GW{week['gw']} \u00b7 "
                 + ("revealed \u00b7 verified" if ok
                    else "revealed \u00b7 verification failed"))
        with st.expander(title):
            st.markdown(_commitment_html(binding), unsafe_allow_html=True)
            st.markdown(_revealed_picks_html(players,
                                             binding.get("record")),
                        unsafe_allow_html=True)
            st.markdown("**Salt**")
            st.code(binding.get("salt") or "", language=None)
            st.markdown("**Canonical record** (exactly as hashed)")
            st.code(binding.get("canonical_record") or "", language="json")


def _chain_section(public: dict) -> None:
    chain = public["chain"]
    section_head("\u26d3\ufe0f", "Hash chain",
                 f"from GW{public['first_proof_gw']} \u00b7 each week "
                 "commits to the previous week's hash")
    if chain["ok"]:
        st.success(
            "Chain intact: every published commitment links to the "
            "previous one"
            + (f", and {chain['revealed_verified']} of "
               f"{chain['revealed_total']} revealed week(s) recompute "
               "exactly." if chain["revealed_total"] else "."))
    else:
        st.error("Chain problems found \u2014 shown, not hidden:")
        for error in chain["errors"]:
            st.markdown(f"- {esc(error)}")
    for link in chain["links"]:
        label = proof_public.state_label(link["state"])
        short = (link["commitment"] or "")[:16]
        detail = f"{short}\u2026" if short else "no commitment"
        if link["verified"] is True:
            detail += " \u00b7 verified"
        elif link["verified"] is False:
            detail += " \u00b7 verification failed"
        st.markdown(
            f"<div class='pf-row'><div><span class='who'>GW{link['gw']}"
            f"</span> <span class='sub'>{esc(label)}</span></div>"
            f"<div class='sub'>{esc(detail)}</div></div>",
            unsafe_allow_html=True)


def _history_section(public: dict, players) -> None:
    history = public["history"]
    season = public["season"]
    section_head("\U0001f4dc", "Season history",
                 "every scored gameweek, player by player")
    if not history:
        st.caption("No scored gameweeks yet.")
        return
    stat_tiles([
        ("Season points", str(season["net_points"]),
         f"GW{season['first_gw']} to GW{season['last_gw']}, after hits",
         "good"),
        ("Gameweeks scored", str(season["gameweeks_scored"]), "", "blue"),
        ("Best week", str(max(int(h["net"] or 0) for h in history)),
         "net points", "gold"),
    ])
    for entry in reversed(history):
        chip = entry.get("chip")
        title = f"GW{entry['gw']}: {entry['net']} pts"
        if chip:
            title += f" \u00b7 {C.CHIP_NAMES.get(chip, chip)}"
        if entry.get("hit"):
            title += f" \u00b7 hit \u2212{entry['hit']}"
        with st.expander(title):
            captain = entry.get("captain")
            if captain is not None:
                note = " (vice-captain stepped in)" \
                    if entry.get("captain_was_vice") else ""
                st.markdown(f"Captain: **{_player_name(players, captain)}**"
                            f"{note}")
            for out_id, in_id in entry.get("autosubs") or []:
                st.markdown(
                    f"Auto-sub: {_player_name(players, out_id)} \u2192 "
                    f"{_player_name(players, in_id)}")
            for out_id, in_id in entry.get("transfers") or []:
                st.markdown(
                    f"Transfer: {_player_name(players, out_id)} \u2192 "
                    f"{_player_name(players, in_id)}")
            rows = sorted(entry["players"],
                          key=lambda r: (r["role"] != "xi",
                                         -r["pts"] * max(r["mult"], 1)))
            html = ["<div class='pf-card'>"]
            for row in rows:
                shown = row["pts"] * max(row["mult"], 1)
                badge = ("<span class='pf-badge'>C</span>"
                         if row["mult"] > 1 else "")
                role = "XI" if row["role"] == "xi" else "bench"
                sub = _player_sub(players, row["id"])
                html.append(
                    f"<div class='pf-row'><div><span class='who'>"
                    f"{esc(_player_name(players, row['id']))}</span>{badge}"
                    f"<div class='sub'>{esc(sub)} \u00b7 {role}</div></div>"
                    f"<div><b>{shown}</b> <span class='sub'>pts"
                    + (f" ({row['pts']} \u00d7 {row['mult']})"
                       if row["mult"] > 1 else "")
                    + "</span></div></div>")
            html.append("</div>")
            st.markdown("".join(html), unsafe_allow_html=True)
    st.markdown(
        f"<div class='pf-foot'>Hash commitments start at "
        f"GW{public['first_proof_gw']}; earlier gameweeks are shown as "
        "normal season history.</div>", unsafe_allow_html=True)


def _render(public: dict, players) -> None:
    focus = public["focus"]
    st.markdown(_PROOF_CSS, unsafe_allow_html=True)
    st.markdown(
        "<div class='pf-hero'><h1>\U0001f512 Beat the AI \u00b7 proof</h1>"
        "<p>An AI manager playing real FPL rules. Its picks are committed "
        "by hash before each deadline and revealed at the deadline, so "
        "anyone can check they were not changed after the fact. No "
        "account needed.</p></div>", unsafe_allow_html=True)
    tiles = [
        (f"GW{focus['gw']} status", focus["state_label"],
         f"deadline {_fmt_time(focus.get('deadline'))}", ""),
    ]
    if focus.get("seconds_to_deadline"):
        tiles.append(("Reveal in", focus["countdown"],
                      "countdown to the FPL deadline", "gold"))
    if public["season"]["gameweeks_scored"]:
        tiles.append(("Season points",
                      str(public["season"]["net_points"]),
                      f"GW{public['season']['first_gw']} to "
                      f"GW{public['season']['last_gw']}", "good"))
    stat_tiles(tiles)
    _focus_section(public, players)
    _revealed_weeks_section(public, players)
    _chain_section(public)
    season = public["season"]
    if season["gameweeks_scored"] and season["first_gw"]:
        # Read-only: sampling is collected internally/by script, never by
        est = data.world_estimate(season["net_points"], season["first_gw"],
                                  season["last_gw"])
        rank_display.render_rank_section(est, season["net_points"],
                                         season["first_gw"],
                                         season["last_gw"])
    _history_section(public, players); _share_section(public, players)
    st.download_button(
        "\u2b07\ufe0f Download public proof data (JSON)",
        data=proof_public.public_json(public),
        file_name="beat-the-ai-proof.json",
        mime="application/json",
        help="Commitments, revealed records and verification results. "
             "Sealed picks, salt and records are never included before "
             "the deadline.")
    st.markdown(
        "<div class='pf-foot'>What this proves: the revealed picks are "
        "the ones committed before the deadline. It does not prove the "
        "picks were good. Verification is recomputed live on every "
        "load from the published salt, record and previous "
        "commitment.</div>", unsafe_allow_html=True)


def _load_public(now: datetime | None = None) -> tuple[dict, object]:
    """Build the public dictionary from storage + the FPL model.

    Read-only: no AI cycle, no writes. If the model (deadlines, player
    names) cannot load, commitments are still shown sealed -- an unknown
    deadline never reveals anything.
    """
    auth_core.init_db()
    locks = ai_store.load_proof_locks()
    weeks, results = data.ai_league(int(time.time() // 60))
    out, players, error = None, None, None
    try:
        with st.spinner("Loading the latest FPL data\u2026"):
            out = data.get_model()
        players = out.df
    except Exception as exc:  # model down: hashes still publish, sealed
        error = exc
    public = proof_public.build_public_proof(
        locks, weeks, results, getattr(out, "events", None),
        now=now or datetime.now(timezone.utc))
    if error is not None:
        st.warning("Live FPL data could not be loaded just now, so "
                   "deadlines and player names may be missing and sealed "
                   "weeks stay sealed. The commitments below are "
                   "unaffected.")
    return public, players


def proof_page() -> None:
    """Public proof page (no login). Refreshes itself every 30 seconds
    so the countdown ticks and the reveal lands at the deadline without
    a manual reload."""
    def _fragment() -> None:
        public, players = _load_public()
        _render(public, players)
    retention.record_once(st.session_state, "proof_view")
    st.fragment(run_every=30)(_fragment)()


def _share_section(public: dict, players) -> None:
    season = public.get("season") or {}
    rank_label = None
    if season.get("net_points") is not None:
        est = data.world_estimate(season["net_points"], season.get("first_gw"), season.get("last_gw")) or {}
        if est.get("ready"):
            rank_label = f"approx. {rank_display.fmt_rank(est['rank'])} (est.)"
    card = retention.share_card_data(public, lambda pid: _player_name(players, pid), rank_label=rank_label)
    st.markdown("#### Share the reveal")
    if card is None:
        st.caption("The share card unlocks after the first deadline reveal - nothing sealed is ever shared.")
        return
    png = retention.share_card_png(card)
    if png:
        st.download_button("Download share card (1080x1920 PNG)", png, file_name=f"fpl-ai-gw{card['gw']}-share.png", mime="image/png", key="proof_share_png")
    st.text_area("Share text (WhatsApp / X)", retention.share_text(card), height=180, key="proof_share_text")
