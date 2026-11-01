"""📸 Import a team from a screenshot: upload a picture of your FPL pitch and it becomes your squad here."""
from __future__ import annotations

import hashlib

import streamlit as st

from core import screenshot

from . import actions
from .components import draw_readonly_squad, esc, wide_button

NEED = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}


def _read(data: bytes, players):
    ss = st.session_state
    h = hashlib.md5(data).hexdigest()
    if ss.get("shot_hash") != h:
        with st.spinner("Reading the screenshot… (the first time takes a few seconds)"):
            boxes = screenshot.read_boxes(data)
            ss.shot_res = screenshot.read_squad(boxes, players, ss.score)
        ss.shot_hash = h
    return h, ss.shot_res


def panel(out, players, expanded: bool = False):
    ss = st.session_state
    with st.expander("📸 Import your team from a screenshot", expanded=expanded or ss.get(f"shot_file_{ss.get('shot_n', 0)}") is not None):
        st.caption("Take a screenshot of your pitch in the FPL app or website (all 15 players visible, bench included) and upload it. "
                   "The names are read from the picture, and you can check the result before it replaces your squad here.")
        f = st.file_uploader("Screenshot", type=["png", "jpg", "jpeg", "webp"], key=f"shot_file_{ss.get('shot_n', 0)}",
                             label_visibility="collapsed")
        if f is None:
            ss.shot_res = ss.shot_hash = None
            return
        try:
            h, res = _read(f.getvalue(), players)
        except ImportError as e:
            st.error("The screenshot reader couldn't start on this server. It needs the `rapidocr-onnxruntime` package (listed in requirements.txt) "
                     "and, on Streamlit Cloud, the system library in packages.txt.")
            st.code(f"{type(e).__name__}: {e}")
            return
        except Exception as e:                                    # a corrupt or unsupported image
            st.error(f"Couldn't read that image: {e}")
            return
        n = len(res.ids)
        if n == 0:
            st.warning("I couldn't find any player names in that picture. Use a clear screenshot of the pitch, with the names visible.")
            return
        pos_of = players["position"].to_dict()
        have = {p: sum(1 for i in res.ids if pos_of[i] == p) for p in NEED}
        miss = [f"{NEED[p] - have[p]} {p}" for p in NEED if have[p] < NEED[p]]
        if res.complete:
            st.success(f"✅ Found all 15 players" + (" and the starting XI / bench split." if res.bench_read else "; I picked the best XI."))
        else:
            st.info(f"Found **{n} of 15** players. Missing: {', '.join(miss)}. They become empty ➕ slots you can fill from the transfer market.")
        if res.extra:
            st.caption(f"{res.extra} other name{'s' if res.extra != 1 else ''} in the picture didn't fit a 15-man squad and were ignored.")
        draw_readonly_squad(res.info, players, "shot")
        if not res.captain_read:
            st.caption("The captain couldn't be read from the picture, so the best one by expected points is shown. "
                       "After importing, open a player and press 👑 Make captain to change it.")
        cost = sum(players.at[i, "now_cost"] for i in res.ids)
        default = 0.0 if res.complete else max(0.0, round(100.0 - cost, 1))
        c1, c2 = st.columns([1, 2])
        with c1:
            st.number_input("Money in the bank (£m)", 0.0, 100.0, default, 0.1, key=f"shot_bank_{h}",
                            help="A screenshot doesn't show it. Check the FPL app; it only matters when you make transfers.")
        with c2:
            st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
            wide_button("✅ Use this team", type="primary", on_click=actions.apply_screenshot, args=(f"shot_bank_{h}",), key="shot_apply")
        st.caption("Players are valued at today's prices, so selling prices and your bank are estimates until you load your team with its FPL ID.")
