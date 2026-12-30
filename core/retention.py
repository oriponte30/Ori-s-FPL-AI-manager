"""Phase 4 retention helpers: privacy-respecting analytics, landing/demo data
and share cards. Pure logic + the existing app DB; no third-party trackers,
no PII in analytics rows (event name, day bucket and a dedupe key only)."""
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
    """Insert one event; returns True only when a new row was written.

    A dedupe_key makes the insert idempotent (weekly returns, signups);
    without one every call counts (page views, guarded per session by
    record_once). No email/IP/user-agent is ever stored."""
    if event not in EVENTS:
        raise ValueError(f"unknown analytics event: {event!r}")
    ts = _now(now)
    key = dedupe_key or uuid.uuid4().hex
    connect = connect or auth_core._connect
    with connect() as (conn, ph):
        cur = conn.cursor()
        _ensure_table(cur)
        verb = "INSERT OR IGNORE" if ph == "?" else "INSERT"
        suffix = "" if ph == "?" else " ON CONFLICT DO NOTHING"
        cur.execute(
            f"{verb} INTO analytics_events (event, dedupe_key, day, created_at) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}){suffix}",
            (event, key, ts.date().isoformat(), ts.isoformat()))
        return cur.rowcount == 1


def record_event_safe(event, **kw):
    """Analytics must never break a page: swallow DB/config failures."""
    try:
        return record_event(event, **kw)
    except Exception:
        return False


def record_once(state, event, **kw):
    """Count an event at most once per browser session (Streamlit reruns
    would otherwise inflate page views). `state` is session_state/dict."""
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
    """Admin summary: totals and last-7-days counts per known event."""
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
            if event not in counts:
                continue
            counts[event]["total"] += n
            if day >= cutoff:
                counts[event]["last_7d"] += n
    return [counts[e] for e in EVENTS]


def is_admin(email, allowlist=None):
    """Admin = email on the ADMIN_EMAILS allowlist (env or passed in from
    Streamlit secrets). No allowlist configured -> nobody is admin."""
    if not email:
        return False
    if allowlist is None:
        allowlist = os.environ.get("ADMIN_EMAILS") or os.environ.get("FPL_ADMIN_EMAILS") or ""
    if isinstance(allowlist, str):
        allowlist = allowlist.replace(";", ",").split(",")
    allowed = {str(a).strip().lower() for a in allowlist if str(a).strip()}
    return email.strip().lower() in allowed


# --- Landing / demo / share data, from the public proof dict only --------

def _name(name_fn, pid):
    if name_fn is not None:
        try:
            label = name_fn(pid)
        except Exception:
            label = None
        if label:
            return str(label)
    return f"#{pid}"


def _history_entry(public, gw):
    for entry in public.get("history") or []:
        if entry.get("gw") == gw:
            return entry
    return None


def landing_stats(public, fair_rank_label=None):
    """Honest live stats for the landing page, straight from proof data."""
    public = public or {}
    season = public.get("season") or {}
    chain = public.get("chain") or {}
    commitments = public.get("commitments") or []
    revealed = sum(1 for c in commitments if c.get("revealed"))
    if commitments and chain.get("ok"):
        chain_label = "Proof chain verified"
    elif commitments:
        chain_label = "Proof chain needs attention"
    else:
        chain_label = "Proof chain starting"
    return {
        "points": season.get("net_points"),
        "weeks": len(public.get("history") or []),
        "fair_rank_label": fair_rank_label or "Estimate pending",
        "chain_ok": bool(chain.get("ok")) if commitments else None,
        "chain_label": chain_label,
        "commitments": len(commitments),
        "revealed": revealed,
        "next_gw": public.get("next_gw"),
        "deadline": public.get("deadline"),
        "latest_revealed_gw": public.get("latest_revealed"),
    }


def _revealed_record(public):
    """The latest revealed commitment record, or None pre-reveal.

    Gating is explicit: the matching commitment must itself be revealed,
    so an unrevealed (pre-deadline) team can never leak into demo/share."""
    gw = public.get("latest_revealed")
    if gw is None:
        return None, None
    for c in public.get("commitments") or []:
        if c.get("gw") == gw:
            if not c.get("revealed") or not c.get("record"):
                return None, None
            return gw, c["record"]
    return None, None


def demo_recommendations(public, name_fn=None):
    """Demo = last revealed team only. Never next-GW picks pre-deadline."""
    public = public or {}
    gw, record = _revealed_record(public)
    if record is None:
        return None
    captain = record.get("captain")
    entry = _history_entry(public, gw) or {}
    return {
        "gw": gw,
        "xi": [{"name": _name(name_fn, pid), "captain": pid == captain}
               for pid in record.get("xi") or []],
        "captain": _name(name_fn, captain) if captain is not None else None,
        "vice_captain": (_name(name_fn, record["vice_captain"])
                         if record.get("vice_captain") is not None else None),
        "bench": [_name(name_fn, pid) for pid in record.get("bench") or []],
        "transfers": [{"out": _name(name_fn, t.get("out")),
                       "in": _name(name_fn, t.get("in"))}
                      for t in record.get("transfers") or []],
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
    season = public.get("season") or {}
    chain = public.get("chain") or {}
    return {
        **demo,
        "season_points": season.get("net_points"),
        "rank_label": rank_label,
        "chain_ok": bool(chain.get("ok")),
    }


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
        names = (["DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
                 if bold else
                 ["DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"])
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
        label = player["name"] + ("  (C)" if player["captain"] else "")
        text((84, y), label, bold=player["captain"], px=50)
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
