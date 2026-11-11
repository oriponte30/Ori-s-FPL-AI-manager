"""Reusable visual pieces: player cards, the pitch, header, rating, xP breakdown."""
from __future__ import annotations

import html

import streamlit as st

from core import config as C
from core import images

from . import actions
from .styles import PITCH_LINES


def esc(x) -> str:
    return html.escape(str(x))


def wide_button(label, **kwargs):
    """Full-width button that works on old and new Streamlit versions."""
    try:
        return st.button(label, width="stretch", **kwargs)
    except TypeError:
        return st.button(label, use_container_width=True, **kwargs)


def pretty_table(df, *, signed=(), row_class=None, decimals: int = 1) -> str:
    """A styled HTML table (replaces the plain black-and-white st.dataframe). `signed` columns get green/red
    colouring; `row_class(row_dict)` can return 'me' / 'ai' to highlight a row."""
    import numbers
    cols = list(df.columns)

    def is_num(v):
        return isinstance(v, numbers.Number) and not isinstance(v, bool)

    def fmt(v):
        if v is None or (isinstance(v, float) and v != v):
            return "—"
        if isinstance(v, float):
            return f"{v:.{decimals}f}"
        return esc(v)

    numeric = {c for c in cols if any(is_num(v) for v in df[c])}
    head = "".join(f"<th class='{'num' if c in numeric else ''}'>{esc(c)}</th>" for c in cols)
    body = []
    for r in df.to_dict("records"):
        cells = []
        for c in cols:
            v = r[c]
            cls = ["num"] if c in numeric else []
            if c in signed and is_num(v) and v == v:
                cls.append("pos" if v > 0 else "neg" if v < 0 else "")
                txt = f"{v:+.{decimals}f}" if isinstance(v, float) else f"{v:+d}"
            else:
                txt = fmt(v)
            cells.append(f"<td class='{' '.join(cls)}'>{txt}</td>")
        rc = row_class(r) if row_class else ""
        body.append(f"<tr class='{rc or ''}'>{''.join(cells)}</tr>")
    return f"<div class='ptw'><table class='ptable'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def card_list(df, *, signed=(), row_class=None, decimals: int = 1) -> str:
    """The same rows as pretty_table, but as a vertical list of cards (the first column is the title, the rest are small labelled values):
    readable on a phone without sideways scrolling."""
    import numbers
    cols = list(df.columns)
    rank_like = {"#", "rank", "pos", "gw", "gameweek", "position"}
    ntitle = 2 if len(cols) > 2 and str(cols[0]).strip().lower() in rank_like else 1

    def is_num(v):
        return isinstance(v, numbers.Number) and not isinstance(v, bool)

    cards = []
    for r in df.to_dict("records"):
        title = " · ".join(esc(r[c]) for c in cols[:ntitle] if r[c] not in (None, ""))
        chips = []
        for c in cols[ntitle:]:
            v = r[c]
            cls = ""
            if v is None or (isinstance(v, float) and v != v):
                txt = "—"
            elif c in signed and is_num(v):
                cls = "pos" if v > 0 else "neg" if v < 0 else ""
                txt = f"{v:+.{decimals}f}" if isinstance(v, float) else f"{v:+d}"
            elif isinstance(v, float):
                txt = f"{v:.{decimals}f}"
            else:
                txt = esc(v)
            chips.append(f"<div class='mk'><div class='ml'>{esc(c)}</div><div class='mv {cls}'>{txt}</div></div>")
        rc = row_class(r) if row_class else ""
        cards.append(f"<div class='mcard {rc or ''}'><div class='mt'>{title}</div><div class='mg'>{''.join(chips)}</div></div>")
    return f"<div class='mlist'>{''.join(cards)}</div>"


def show_table(df, **kw):
    if st.session_state.get("phone"):
        st.markdown(card_list(df, **kw), unsafe_allow_html=True)
    else:
        st.markdown(pretty_table(df, **kw), unsafe_allow_html=True)


# ---- shared "v2" building blocks: stat tiles, section headings, transfer rows ----------------------------------
def stat_tiles(items) -> None:
    """A row of stat tiles. items: (label, value, sub=None, tone='') with tone in '', 'good', 'bad', 'gold'."""
    h = []
    for it in items:
        label, value = it[0], it[1]
        sub = it[2] if len(it) > 2 else None
        tone = it[3] if len(it) > 3 else ""
        h.append(f"<div class='tile {tone}'><div class='tl'>{esc(label)}</div><div class='tv'>{esc(value)}</div>"
                 + (f"<div class='ts'>{esc(sub)}</div>" if sub else "") + "</div>")
    st.markdown("<div class='tiles'>" + "".join(h) + "</div>", unsafe_allow_html=True)


def section_head(icon: str, title: str, sub: str = "") -> None:
    st.markdown(f"<div class='sec-h'><span class='sec-ic'>{icon}</span><span class='sec-t'>{esc(title)}</span>"
                + (f"<span class='sec-s'>{esc(sub)}</span>" if sub else "") + "</div>", unsafe_allow_html=True)


def _shirt(players, i) -> str:
    try:
        return shirt_img(players.loc[i])
    except Exception:                                                # noqa: BLE001
        return ""


def move_row_html(players, o, n) -> str:
    """One transfer as two cards: the player going out, an arrow, the player coming in (with shirts, club and price)."""
    po, pn = players.loc[o], players.loc[n]
    return ("<div class='mv-tr'>"
            f"<div class='mv-out'>{_shirt(players, o)}<div class='mv-pn'><b>{esc(po['web_name'])}</b>"
            f"<i>{esc(po['team_short'])} · {esc(po['position'])} · £{po['now_cost']:.1f}m</i></div><span class='mv-tag'>OUT</span></div>"
            "<div class='mv-arrow'>➜</div>"
            f"<div class='mv-in'>{_shirt(players, n)}<div class='mv-pn'><b>{esc(pn['web_name'])}</b>"
            f"<i>{esc(pn['team_short'])} · {esc(pn['position'])} · £{pn['now_cost']:.1f}m</i></div><span class='mv-tag'>IN</span></div>"
            "</div>")


# ---- images ------------------------------------------------------------------------------------------------
def shirt_img(p) -> str:
    gk = "_1" if p["position"] == "GKP" else ""
    url = C.SHIRT_URL.format(code=p["team_code"], gk=gk)
    return f"<img class='shirt' loading='lazy' alt='' src='{url}'>"


def face_html(p, extra_class: str = "", wait: bool = True) -> str:
    """One face photo (the first URL that really exists, see core.images), or a plain silhouette when there is none.
    Never stacked layers: transparent photo edges used to show the next photo through."""
    fetch = images.face_url if wait else images.face_url_nowait
    url = fetch(p["code"]) if p.get("code") is not None else None
    if url:
        bg = f"background-image:url('{url}');background-size:cover;background-position:center top;"
    else:
        bg = "background-size:80%;"
    return f"<div class='face {extra_class}' style=\"{bg}\"></div>"


def fdr_class(p) -> str:
    """Colour of the next-opponent tag: the model's position-aware difficulty (attackers vs the opponent's defence,
    defenders vs the opponent's attack) when available, FPL's generic FDR otherwise."""
    if p.get("n_fixtures", 1) == 0:
        return "f0"
    d = p.get("pfdr_g1", p.get("fdr_g1", 3))
    return f"f{int(round(min(5, max(1, d))))}"


_FINISH = {
    "proven": "a proven finisher: goals above xG in past seasons too",
    "poor": "a below-average finisher in past seasons",
    "hot_proven": "scoring well above xG, and he has done so in past seasons too: trusted as real skill",
    "hot_unproven": "scoring well above xG but never did before: a hot streak, counted with caution",
    "hot_unknown": "scoring well above xG with no past data to confirm it: counted with caution",
    "cold_cheap": "scoring well below xG and cheap for his position: a rebound differential",
    "cold_cheap_poor": "scoring below xG, cheap, but also below xG in past seasons: partly a differential",
    "cold_pricey": "scoring well below xG and not cheap: the poor finishing is treated as real",
}
_ASSIST = {
    "proven": "assists above xA in past seasons: a reliable creator",
    "poor": "assists below xA in past seasons",
    "hot_proven": "assists well above xA, as in past seasons: trusted",
    "hot_unproven": "assists well above xA but never before: luck, counted with caution",
    "hot_unknown": "assists well above xA, no past data: counted with caution",
    "cold_cheap": "assists well below xA and cheap: a differential (teammates should start finishing)",
    "cold_cheap_poor": "assists below xA, cheap, and below xA in past seasons too",
    "cold_pricey": "assists well below xA and not cheap: treated as a real weakness",
}


def insight_notes(p) -> list[str]:
    """Plain-English reasons behind a player's xP that the numbers alone don't show."""
    out = []
    if p["position"] != "GKP" and p.get("finish_note"):
        out.append("⚽ Goals: " + _FINISH[p["finish_note"]])
    if p["position"] in ("MID", "FWD", "DEF") and p.get("assist_note"):
        out.append("👟 Assists: " + _ASSIST[p["assist_note"]])
    conv = p.get("team_conv", 1.0)
    if p["position"] in ("MID", "FWD", "DEF") and (conv >= 1.08 or conv <= 0.92):
        out.append("🎯 His team " + ("converts its chances well" if conv >= 1.08 else "wastes its chances")
                   + f" (goals/xG {conv:.2f}), which " + ("lifts" if conv >= 1.08 else "lowers") + " his expected assists.")
    roles = []
    if p.get("penalties_order", 0) in (1, 2, 3):
        roles.append(f"penalties (#{int(p['penalties_order'])})")
    if p.get("corners_and_indirect_freekicks_order", 0) in (1, 2):
        roles.append(f"corners (#{int(p['corners_and_indirect_freekicks_order'])})")
    if p.get("direct_freekicks_order", 0) in (1, 2):
        roles.append(f"free kicks (#{int(p['direct_freekicks_order'])})")
    if roles and p["position"] != "GKP":
        out.append("🎯 Set pieces: takes " + ", ".join(roles) + (f" · +{p.get('sp_bonus', 0):.2f} goal/assist per 90 counted"
                                                                  if p.get("sp_bonus", 0) > 0.002 else " · already reflected in his own numbers"))
    if p.get("pfdr_g1") is not None and p.get("n_fixtures", 1) >= 1:
        who = ("the opponent's defence" if p["position"] == "FWD" else
               "the opponent's attack" if p["position"] in ("GKP", "DEF") else "the opponent's defence and attack")
        out.append(f"📅 Next fixture difficulty for his position: {p['pfdr_g1']:.1f}/5 (judged by {who}).")
    return out


def state_icon(p) -> str:
    if p["status"] in ("i", "s", "u", "n") or p["chance_next"] < 100:
        return "🚑" if p["status"] != "s" else "🟥"
    d = p.get("form_delta", 0.0)
    if p.get("exposure", 0) >= 3 and d >= 1.6:
        return "🔥"
    if p.get("exposure", 0) >= 3 and d <= -1.6:
        return "❄️"
    return ""


# ---- cards -------------------------------------------------------------------------------------------------
def player_card(p: dict, key: str, ctx: str, *, tag: str = "", cap: bool = False, vice: bool = False,
                css: str = "", show_opp: bool = True, stat: str | None = None, opp_k: int | None = None):
    """Pitch/bench card. opp_k: show the opponent of that upcoming gameweek (1 = next) instead of the next one. The invisible Streamlit button stretched over it receives the click."""
    badge = "<span class='badge'>C</span>" if cap else ("<span class='badge v'>V</span>" if vice else "")
    icon = state_icon(p)
    st_html = f"<span class='pstate'>{icon}</span>" if icon else ""
    tag_html = f"<div class='slot-tag'>{esc(tag)}</div>" if tag else ""
    if show_opp and opp_k and f"opp_g{opp_k}" in p:
        d = p.get(f"pfdr_g{opp_k}", 3)
        opp = f"<div class='popp f{int(round(min(5, max(1, d))))}'>{esc(p[f'opp_g{opp_k}'])}</div>"
    else:
        opp = f"<div class='popp {fdr_class(p)}'>{esc(p['next_opponent'])}</div>" if show_opp else ""
    stat_txt = esc(stat) if stat is not None else f"£{p['now_cost']:.1f}m · xP {p['xp']:.1f}"
    with st.container(key=f"card_{ctx}_{key}"):
        st.markdown(
            f"<div class='pcard {css}'>{tag_html}<div class='pimg'>{shirt_img(p)}{badge}{st_html}</div>"
            f"<div class='pname'>{esc(p['web_name'])}</div>"
            f"<div class='pstat'>{stat_txt}</div>{opp}</div>",
            unsafe_allow_html=True)
        st.button("open", key=f"cbtn_{ctx}_{key}", on_click=actions.on_card_click, args=(ctx, int(p["id"])),
                  help=f"{p['full_name']} · open profile")


def market_card(p: dict, key: str, ctx: str, *, show_pos: bool = False, dim: bool = False, note: str = "", warn: str = ""):
    sub = f"{esc(p['team_name'])} • {esc(p['position'])}" if show_pos else esc(p["team_name"])
    icon = state_icon(p)
    nm = esc(p["web_name"]) + (f" {icon}" if icon else "")
    n3 = sum(p.get(f"xp_g{k}", 0.0) for k in (1, 2, 3))
    with st.container(key=f"card_{ctx}_{key}"):
        st.markdown(
            f"<div class='pcard dark {'out' if dim else ''}' style='margin-bottom:8px;'>{face_html(p, wait=False)}"
            f"<div class='pname' style='margin-top:6px;'>{nm}</div>"
            f"<div class='pmeta'>{sub}</div>"
            f"<div class='pstat'>£{p['now_cost']:.1f}m · xP {p['xp']:.1f}</div>"
            f"<div class='popp {fdr_class(p)}'>{esc(p['next_opponent'])}</div>"
            f"<div class='pmeta'>Next 3 GW: {n3:.1f} · Own {p['selected_by_percent']:.1f}%</div>"
            f"{f'<div class=pmeta>{esc(note)}</div>' if note else ''}"
            f"{f'<div class=pwarn>{esc(warn)}</div>' if warn else ''}</div>",
            unsafe_allow_html=True)
        st.button("open", key=f"cbtn_{ctx}_{key}", on_click=actions.on_card_click, args=(ctx, int(p["id"])),
                  help=f"{p['full_name']} · open profile")


def player_rows(players, items: list, ctx: str = "airow") -> None:
    """Modern list rows with a photo for each player; tapping a row opens his profile (like a card on the pitch).
    items: dicts with pid (int) and optionally name, sub (small line, html allowed), pill ('' | 'C' | 'V' | text), pill_cls, big, bigsub, tone ('hi'|'neg'|''), cls ('bench'|'sub'|'out'|'')."""
    with st.container(key=f"prows_{ctx}"):
        for it in items:
            pid = int(it["pid"])
            if pid not in players.index:
                continue
            p = players.loc[pid]
            badge = "".join(f"<span class='pb {c}'>{esc(t)}</span>" for t, c in it.get("badges", []))
            sub = it.get("sub", f"<b>{esc(p['team_short'])}</b> · {esc(p['position'])}")
            with st.container(key=f"card_prow_{ctx}_{pid}"):
                st.markdown(f"<div class='prow {it.get('cls', '')}'>{face_html(p)}<div><div class='pn'>{esc(p['web_name'])}{badge}</div>"
                            f"<div class='ps'>{sub}</div></div>"
                            f"<div class='pv {it.get('tone', '')}'><b>{esc(it.get('big', ''))}</b><span>{esc(it.get('bigsub', ''))}</span></div></div>",
                            unsafe_allow_html=True)
                st.button("open", key=f"cbtn_prow_{ctx}_{pid}", on_click=actions.on_card_click, args=(ctx, pid),
                          help=f"{p['full_name']} · open profile")


# ---- pitch ---------------------------------------------------------------------------------------------------
def _row(cards, n_slots: int = 5):
    """Centre a row of cards using spacer columns so every card has the same width."""
    n = len(cards)
    pad = (n_slots - n) / 2
    cols = st.columns(([pad] if pad > 0 else []) + [1] * n + ([pad] if pad > 0 else []), gap="small")
    cols = cols[1:-1] if pad > 0 else cols
    for col, fn in zip(cols, cards):
        with col:
            fn()


def draw_squad(sq, players, ctx: str, stat=None, show_opp: bool = True, opp_k: int | None = None):
    """The pitch (XI by position) and the bench. Clicks go through actions.on_card_click / on_slot_click."""
    ss = st.session_state
    rows = players.loc[sq.ids].to_dict("index") if sq.ids else {}
    swap = ss.mode == "swap" and ctx == "pitch"
    targets = sq.valid_swap_targets(ss.swap_src) if swap and ss.swap_src in sq.info else set()

    def css_for(pid):
        if not swap:
            return ""
        if pid == ss.swap_src:
            return "source"
        return "target" if pid in targets else "out"

    xi = sorted([i for i in sq.ids if sq.info[i]["order"] <= 11], key=lambda i: sq.info[i]["order"])
    bench = sorted([i for i in sq.ids if sq.info[i]["order"] > 11], key=lambda i: sq.info[i]["order"])

    def card_fn(pid, tag=""):
        p, v = rows[pid], sq.info[pid]
        return lambda: player_card(p, str(pid), ctx, tag=tag, cap=v["is_cap"], vice=v["is_vice"], css=css_for(pid),
                                   show_opp=show_opp, stat=stat(pid) if stat else None, opp_k=opp_k)

    def slot_fn(vac):
        def draw():
            with st.container(key=f"card_{ctx}_slot{vac['order']}"):
                st.markdown(f"<div class='empty-slot'><span style='font-size:28px;'>➕</span>"
                            f"<span>Add {esc(vac['pos'])}</span></div>", unsafe_allow_html=True)
                st.button("add", key=f"cbtn_{ctx}_slot{vac['order']}", on_click=actions.on_slot_click,
                          args=(vac["pos"],), help=f"Pick a {vac['pos']}")
        return draw

    with st.container(key=f"pitch_{ctx}" if ctx != "pitch" else "pitch"):
        st.markdown(PITCH_LINES, unsafe_allow_html=True)
        for pos in ("FWD", "MID", "DEF", "GKP"):
            fns = [card_fn(i) for i in xi if rows[i]["position"] == pos]
            fns += [slot_fn(v) for v in sq.vacancies if v["pos"] == pos and v["order"] <= 11]
            if fns:
                _row(fns)

    with st.container(key="bench" if ctx == "pitch" else f"bench_{ctx}"):
        st.markdown("<div class='bench-title'>BENCH</div>", unsafe_allow_html=True)
        fns = []
        for i in bench:
            o = sq.info[i]["order"]
            fns.append(card_fn(i, "GK" if o == 12 else f"Sub {o - 12}"))
        fns += [slot_fn(v) for v in sq.vacancies if v["order"] > 11]
        if fns:
            _row(fns, n_slots=max(4, len(fns)))


def static_card_html(p: dict, *, tag: str = "", cap: bool = False, vice: bool = False) -> str:
    """The same card as the pitch, without a click target (used for the AI's squad)."""
    badge = "<span class='badge'>C</span>" if cap else ("<span class='badge v'>V</span>" if vice else "")
    icon = state_icon(p)
    st_html = f"<span class='pstate'>{icon}</span>" if icon else ""
    tag_html = f"<div class='slot-tag'>{esc(tag)}</div>" if tag else ""
    return (f"<div class='pcard'>{tag_html}<div class='pimg'>{shirt_img(p)}{badge}{st_html}</div>"
            f"<div class='pname'>{esc(p['web_name'])}</div>"
            f"<div class='pstat'>£{p['now_cost']:.1f}m · xP {p['xp']:.1f}</div>"
            f"<div class='popp {fdr_class(p)}'>{esc(p['next_opponent'])}</div></div>")


def draw_readonly_squad(info: dict, players, ctx: str = "ai", stat=None, css=None, show_opp: bool = True, opp_k: int | None = None):
    """A pitch + bench for a lineup {pid: {order, is_cap, is_vice}} that can't be edited (the AI's team, a rival's team, a
    what-if). Cards are clickable: they open the player's profile, exactly like on the Squad tab.
    stat(pid) -> text for the stat line (default £ · xP); css(pid) -> extra card class (e.g. 'source' = green outline)."""
    rows = players.loc[list(info)].to_dict("index")
    order = sorted(info, key=lambda i: info[i]["order"])
    xi, bench = order[:11], order[11:]

    def fn(pid, tag=""):
        v = info[pid]
        return lambda: player_card(rows[pid], str(pid), ctx, tag=tag, cap=v["is_cap"], vice=v["is_vice"],
                                   css=css(pid) if css else "", show_opp=show_opp, stat=stat(pid) if stat else None, opp_k=opp_k)

    with st.container(key=f"pitch_{ctx}"):
        st.markdown(PITCH_LINES, unsafe_allow_html=True)
        for pos in ("FWD", "MID", "DEF", "GKP"):
            fns = [fn(i) for i in xi if rows[i]["position"] == pos]
            if fns:
                _row(fns)
    with st.container(key=f"bench_{ctx}"):
        st.markdown("<div class='bench-title'>BENCH</div>", unsafe_allow_html=True)
        _row([fn(i, "GK" if info[i]["order"] == 12 else f"Sub {info[i]['order'] - 12}") for i in bench],
             n_slots=max(4, len(bench)))


# ---- header / rating / breakdown -------------------------------------------------------------------------
def header(next_gw, deadline_txt, sq, players, hit, free_left):
    chip = {"WC": "🃏 Wildcard", "FH": "🎩 Free Hit", "TC": "👑 Triple Captain", "BB": "🪑 Bench Boost"}.get(sq.active_chip)
    chips = f"<span class='chip gold'>{chip} active</span>" if chip else ""
    hit_chip = f"<span class='chip red'>−{hit} pts</span>" if hit else ""
    made = sq.transfers_made()
    value = sq.value(players)
    st.markdown(f"""
    <div class='top-card'>
      <div><h1>🎯 Next: Gameweek {next_gw}</h1><div class='sub'>{esc(deadline_txt)}</div></div>
      <div class='stats'>
        <div class='l1'>Squad {len(sq.ids)}/15 · Transfers {made}{hit_chip} · Free {free_left}{chips}</div>
        <div class='l2'>Value £{value:.1f}m · Bank £{sq.bank:.1f}m</div>
      </div>
    </div>""", unsafe_allow_html=True)
    if sq.bank < -0.001:
        st.markdown(f"<div class='warn-bar'>⚠️ Over budget by £{abs(sq.bank):.1f}m — fix this before making these moves on the FPL site.</div>",
                    unsafe_allow_html=True)


def rating_card(score: int, caption: str):
    color = "#27ae60" if score >= 80 else "#f39c12" if score >= 60 else "#e74c3c"
    st.markdown(f"""
    <div class='rating'><div style='display:flex;align-items:baseline;gap:10px;'>
      <span style='font-weight:800;color:#2c3e50;'>📈 Team AI Rating</span>
      <span class='num' style='color:{color}'>{score}<span style='font-size:18px;color:#7f8c8d'> / 100</span></span></div>
      <div class='bar'><div style='width:{score}%'></div></div><div class='cap'>{esc(caption)}</div></div>""",
                unsafe_allow_html=True)


BREAKDOWN = [("bd_app", "Appearance"), ("bd_goals", "Goals"), ("bd_assists", "Assists"), ("bd_cs", "Clean sheet"),
             ("bd_gc", "Goals conceded"), ("bd_saves", "Saves"), ("bd_bonus", "Bonus"),
             ("bd_dc", "Def. contribution"), ("bd_misc", "Cards & other")]


def breakdown_html(p) -> str:
    vals = [(label, float(p.get(col, 0.0))) for col, label in BREAKDOWN]
    vals = [(l, v) for l, v in vals if abs(v) >= 0.005]
    top = max([abs(v) for _, v in vals] + [1.0])
    rows = "".join(
        f"<div class='bd-row'><span class='nm'>{l}</span><div class='bar'><div class='{'neg' if v < 0 else ''}' "
        f"style='width:{min(100, abs(v) / top * 100):.0f}%'></div></div><span class='val'>{v:+.2f}</span></div>"
        for l, v in vals)
    return rows or "<div class='pmeta'>No projected points (not expected to play).</div>"
