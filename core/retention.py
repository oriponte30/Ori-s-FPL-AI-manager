"""Phase 4 retention helpers: privacy-respecting analytics, landing/demo data
and share cards. Pure logic + the existing app DB; no third-party trackers,
no PII in analytics rows (event name, day bucket and a dedupe key only).

Demo/share data comes only from the public proof dict, and only from a
binding commitment whose record proof_public has already revealed (sealed
records are never in that dict), so pre-deadline picks cannot leak here."""
import hashlib
import io
import os
import uuid
from datetime import datetime, timedelta, timezone

from core import auth as auth_core

EVENTS = ("landing_view", "proof_view", "signup", "weekly_return")


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _ensure_table(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS analytics_events ("
        "event TEXT NOT NULL, dedupe_key TEXT NOT NULL, day TEXT NOT NULL, "
        "created_at TEXT NOT NULL, PRIMARY KEY (event, dedupe_key))")


def record_event(event, dedupe_key=None, now=None, connect=None):
    """Insert one event; True only when a new row was written. A dedupe_key
    makes it idempotent (weekly returns); without one every call counts
    (page views, guarded per session by record_once). No PII is stored."""
    if event not in EVENTS:
        raise ValueError(f"unknown analytics event: {event!r}")
    ts = _now(now)
    connect = connect or auth_core._connect
    with connect() as (conn, ph):
        cur = conn.cursor()
        _ensure_table(cur)
        verb = "INSERT OR IGNORE" if ph == "?" else "INSERT"
        suffix = "" if ph == "?" else " ON CONFLICT DO NOTHING"
        cur.execute(
            f"{verb} INTO analytics_events (event, dedupe_key, day, created_at) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}){suffix}",
            (event, dedupe_key or uuid.uuid4().hex,
             ts.date().isoformat(), ts.isoformat()))
        return cur.rowcount == 1


def record_event_safe(event, **kw):
    """Analytics must never break a page: swallow DB/config failures."""
    try:
        return record_event(event, **kw)
    except Exception:
        return False


def record_once(state, event, **kw):
    """Count at most once per browser session (Streamlit reruns would
    otherwise inflate page views). `state` is session_state/dict."""
    flag = f"_analytics_{event}"
    if state.get(flag):
        return False
    state[flag] = True
    return record_event_safe(event, **kw)


def weekly_dedupe_key(user_id, now=None):
    iso = _now(now).isocalendar()
    raw = f"{iso[0]}-W{iso[1]:02d}:{user_id}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def record_weekly_return(state, user_id, now=None):
    if user_id is None:
        return False
    return record_once(state, "weekly_return", now=now,
                       dedupe_key=weekly_dedupe_key(user_id, now))


def analytics_summary(now=None, connect=None):
    """Admin summary: total and last-7-days counts per known event."""
    ts = _now(now)
    connect = connect or auth_core._connect
    counts = {e: {"event": e, "total": 0, "last_7d": 0} for e in EVENTS}
    cutoff = (ts.date() - timedelta(days=6)).isoformat()
    with connect() as (conn, _ph):
        cur = conn.cursor()
        _ensure_table(cur)
        cur.execute("SELECT event, day, COUNT(*) FROM analytics_events "
                    "GROUP BY event, day")
        for event, day, n in cur.fetchall():
            if event in counts:
                counts[event]["total"] += n
                if day >= cutoff:
                    counts[event]["last_7d"] += n
    return [counts[e] for e in EVENTS]


def is_admin(email, allowlist=None):
    """Admin = email on the ADMIN_EMAILS allowlist (env, or passed in from
    Streamlit secrets). No allowlist configured -> nobody is admin."""
    if not email:
        return False
    if allowlist is None:
        allowlist = (os.environ.get("ADMIN_EMAILS")
                     or os.environ.get("FPL_ADMIN_EMAILS") or "")
    if isinstance(allowlist, str):
        allowlist = allowlist.replace(";", ",").split(",")
    allowed = {str(a).strip().lower() for a in allowlist if str(a).strip()}
    return email.strip().lower() in allowed


# --- Landing / demo / share data, from the public proof dict only --------
# public = {focus:{gw,state,deadline,...}, season:{net_points,first_gw,
# last_gw,gameweeks_scored}, chain:{ok,errors,links,revealed_verified,total},
# weeks:[{gw,commitments:[{binding,record,verification,...}]}], history:[...]}

def _name(name_fn, pid):
    if name_fn is not None and pid is not None:
        try:
            label = name_fn(pid)
        except Exception:
            label = None
        if label:
            return str(label)
    return f"#{pid}"


def _revealed_record(public):
    """(gw, record) of the latest revealed binding commitment, else (None, None).

    A record is present in the public dict only after its deadline reveal;
    a failed verification is never presented as a proven team."""
    best = (None, None)
    for week in public.get("weeks") or []:
        for c in week.get("commitments") or []:
            if not c.get("binding") or not c.get("record"):
                continue
            verification = c.get("verification") or {}
            if verification.get("ok") is False:
                continue
            gw = week.get("gw")
            if gw is not None and (best[0] is None or gw > best[0]):
                best = (gw, c["record"])
    return best


def landing_stats(public, fair_rank_label=None):
    """Honest live stats for the landing page, straight from proof data."""
    public = public or {}
    season = public.get("season") or {}
    chain = public.get("chain") or {}
    focus = public.get("focus") or {}
    total = chain.get("total") or len(chain.get("links") or [])
    if total and chain.get("ok"):
        chain_label = "Proof chain verified"
    elif total:
        chain_label = "Proof chain needs attention"
    else:
        chain_label = "Proof chain starting"
    return {
        "points": season.get("net_points"),
        "weeks": season.get("gameweeks_scored") or len(public.get("history") or []),
        "first_gw": season.get("first_gw"),
        "last_gw": season.get("last_gw"),
        "fair_rank_label": fair_rank_label or "Estimate pending",
        "chain_ok": bool(chain.get("ok")) if total else None,
        "chain_label": chain_label,
        "commitments": total,
        "revealed": chain.get("revealed_verified") or 0,
        "next_gw": focus.get("gw"),
        "deadline": focus.get("deadline"),
        "focus_state": focus.get("state"),
        "latest_revealed_gw": _revealed_record(public)[0],
    }


def _transfer_pair(t):
    if isinstance(t, dict):
        return t.get("out"), t.get("in")
    if isinstance(t, (list, tuple)) and len(t) == 2:
        return t[0], t[1]
    return None, None


def demo_recommendations(public, name_fn=None):
    """Demo = last revealed team only. Never next-GW picks pre-deadline."""
    public = public or {}
    gw, record = _revealed_record(public)
    if record is None:
        return None
    captain = record.get("captain")
    vice = record.get("vice", record.get("vice_captain"))
    entry = next((h for h in public.get("history") or [] if h.get("gw") == gw), {})
    transfers = []
    for t in record.get("transfers") or []:
        out_id, in_id = _transfer_pair(t)
        if out_id is not None and in_id is not None:
            transfers.append({"out": _name(name_fn, out_id),
                              "in": _name(name_fn, in_id)})
    return {
        "gw": gw,
        "xi": [{"name": _name(name_fn, pid), "captain": pid == captain}
               for pid in record.get("xi") or []],
        "captain": _name(name_fn, captain) if captain is not None else None,
        "vice_captain": _name(name_fn, vice) if vice is not None else None,
        "bench": [_name(name_fn, pid) for pid in record.get("bench") or []],
        "transfers": transfers,
        "chip": record.get("chip"),
        "points": entry.get("net"),
        "note": "Last revealed team: locked before the deadline, "
                "shown only after it.",
    }


def share_card_data(public, name_fn=None, rank_label=None):
    """Share data for reveal/weekly result; None until reveal."""
    public = public or {}
    demo = demo_recommendations(public, name_fn=name_fn)
    if demo is None:
        return None
    return {**demo,
            "season_points": (public.get("season") or {}).get("net_points"),
            "rank_label": rank_label,
            "chain_ok": bool((public.get("chain") or {}).get("ok"))}


def share_text(data, url=None):
    if not data:
        return ""
    xi = ", ".join(p["name"] + (" (C)" if p["captain"] else "")
                   for p in data.get("xi") or [])
    lines = [f"Ori's AI FPL team — GW{data['gw']} revealed"]
    if data.get("points") is not None:
        lines.append(f"GW points: {data['points']}")
    if data.get("season_points") is not None:
        lines.append(f"Season points (fair, since GW8): {data['season_points']}")
    if data.get("rank_label"):
        lines.append(f"Fair rank since GW8: {data['rank_label']}")
    if xi:
        lines.append(f"XI: {xi}")
    lines.append("Locked before the deadline, revealed after it. No edits, no excuses.")
    if url:
        lines.append(url)
    lines.append("#FPL")
    return "\n".join(lines)


def share_card_png(data, size=(1080, 1920)):
    """Story-size (1080x1920) PNG; also fine for WhatsApp/X. None pre-reveal."""
    if not data:
        return None
    from PIL import Image, ImageDraw, ImageFont

    width, height = size
    img = Image.new("RGB", size, (13, 27, 42))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, 300], fill=(0, 90, 60))
    draw.rectangle([0, height - 180, width, height], fill=(0, 90, 60))

    def font(bold, px):
        names = (["DejaVuSans-Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] if bold else
                 ["DejaVuSans.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"])
        for name in names:
            try:
                return ImageFont.truetype(name, px)
            except Exception:
                continue
        return ImageFont.load_default()

    def text(xy, value, bold=False, px=44, fill=(255, 255, 255)):
        draw.text(xy, str(value)[:64], font=font(bold, px), fill=fill)

    text((64, 56), "Ori's AI FPL Team", bold=True, px=76)
    text((64, 160), f"GW{data['gw']} — revealed", px=52, fill=(210, 255, 225))
    y = 360
    stats = []
    if data.get("points") is not None:
        stats.append(f"GW points: {data['points']}")
    if data.get("season_points") is not None:
        stats.append(f"Season (fair since GW8): {data['season_points']} pts")
    if data.get("rank_label"):
        stats.append(f"Fair rank since GW8: {data['rank_label']}")
    stats.append("Proof chain: verified" if data.get("chain_ok")
                 else "Proof chain: see public proof page")
    for line in stats:
        text((64, y), line, bold=True, px=50)
        y += 78
    y += 30
    text((64, y), "Starting XI", bold=True, px=54, fill=(255, 215, 0))
    y += 92
    for player in data.get("xi") or []:
        text((84, y), player["name"] + ("  (C)" if player["captain"] else ""),
             bold=player["captain"], px=50)
        y += 76
    if data.get("bench"):
        y += 24
        text((64, y), "Bench: " + ", ".join(data["bench"]), px=40,
             fill=(190, 205, 220))
    text((64, height - 140), "Locked before deadline. Revealed after.", px=42)
    text((64, height - 84), "Public proof: ?proof=1", px=42, fill=(210, 255, 225))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
