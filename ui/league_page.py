"""Bot League page: in-app after sign-in (nav, or ?league=1), read-only.

Renders ONLY core.league_public.build_public_league output, which
gates every bot through build_public_proof: sealed picks stay
hidden (commitment + deadline only) until the deadline reveal.
"""
from __future__ import annotations

import streamlit as st

from core import league_public
from core.league_sharecard import render_league_card


def is_league_request(query_params) -> bool:
    try:
        return str(query_params.get("league", "")) in ("1", "true", "yes")
    except Exception:
        return False


def league_page(events=None, names=None):
    data = league_public.build_public_league(events=events, names=names)
    st.title("Bot League")
    st.caption(data["label"])
    st.subheader("League table")
    st.dataframe([{"#": r["rank"], "Bot": r["name"],
                   "Points": r["total_points"],
                   "GW pts": r["gw_points"],
                   "Move": r["movement"]} for r in data["table"]],
                 hide_index=True, use_container_width=True)
    if data["weekly_winner"]:
        w = data["weekly_winner"]
        st.success(f"GW{w["gw"]} winner: " + ", ".join(w["bots"]) + f" ({w["points"]} pts)")
    if data["commentary"]:
        st.subheader("Weekly commentary")
        for line in data["commentary"]:
            st.write("- " + line)
    st.subheader("The bots")
    for bot in data["bots"]:
        focus = bot["proof"].get("focus") or {}
        state = focus.get("state_label") or focus.get("state") or "waiting"
        with st.expander(f"{bot["name"]} - {bot["tagline"]} ({state})"):
            st.write(bot["description"])
            if focus.get("commitment"):
                st.code(focus["commitment"], language=None)
            if focus.get("deadline"):
                st.caption("Deadline: " + str(focus["deadline"]))
            latest = bot["proof"].get("latest_revealed")
            if latest:
                st.write("Latest revealed picks:")
                st.json(latest)
            else:
                st.caption("Picks are sealed until the deadline.")
    st.subheader("Share card")
    png = render_league_card(data)
    st.image(png, use_container_width=True)
    st.download_button("Download league card", png,
                       file_name="bot-league.png", mime="image/png")
