"""Shared rank display for the public proof page and the internal AI page.

Only the fair since-GW8 rank is shown:

Fair since-GW8 estimate -- sampled managers scored over the same
   gameweeks as the AI, with a 95% confidence interval, sample size and
   coverage.  This is the headline comparison.

Formatting helpers are pure (unit-tested); only ``render_rank_section``
touches Streamlit.
"""
from __future__ import annotations


def fmt_rank(n) -> str:
    return f"{int(round(n)):,}"



def estimate_text(est, ai_total, start_gw, through_gw) -> str:
    """Headline fair-comparison sentence for every estimate state."""
    if not est or not est.get("ready"):
        n = (est or {}).get("n", 0)
        need = (est or {}).get("need")
        suffix = f" ({n:,} sampled so far" + (f", need {need:,})" if need else ")")
        return ("Fair rank estimate is still building its manager sample" + suffix + ".")
    cohort = ("present for every week" if est.get("cohort") == "full_window"
              else "sampled (full-window cohort still too small)")
    return (
        f"{ai_total} net pts in GW{start_gw}-{through_gw} beats an estimated "
        f"{est['percentile']:.1f}% of managers {cohort} over the same "
        f"gameweeks (95% CI {est['percentile_lo']:.1f}-{est['percentile_hi']:.1f}%), "
        f"about rank {fmt_rank(est['rank'])} "
        f"(95% CI {fmt_rank(est['rank_lo'])}-{fmt_rank(est['rank_hi'])}) "
        f"of {fmt_rank(est['total_players'])}.")


def sample_text(est) -> str | None:
    """Sample size / coverage / distribution line, or None if not ready."""
    if not est or not est.get("ready"):
        return None
    parts = [f"Sample: {est['n']:,} managers"]
    cov = est.get("coverage")
    if cov:
        parts.append(
            f"coverage {cov['coverage'] * 100:.0f}% "
            f"({cov['found']:,} found of {cov['attempted']:,} drawn IDs; "
            f"{cov['not_found']:,} not found and excluded, never counted as 0)")
    if est.get("excluded_partial"):
        parts.append(f"{est['excluded_partial']:,} partial-window managers excluded")
    if est.get("excluded_invalid"):
        parts.append(f"{est['excluded_invalid']:,} legacy not-found rows excluded")
    d = est.get("distribution") or {}
    if d:
        parts.append(
            "sampled totals over the same GWs: "
            f"median {d['median']:.0f}, mean {d['mean']:.0f}, "
            f"p25 {d['p25']:.0f}, p75 {d['p75']:.0f}, "
            f"p10 {d['p10']:.0f}, p90 {d['p90']:.0f}")
    return "; ".join(parts) + "."


METHODOLOGY = (
    "This is an estimate, not an exact rank. Method: the fair estimate draws manager IDs uniformly, stratified "
    "across the ID range, scores each over exactly the AI's gameweeks, "
    "excludes not-found IDs and managers who were not present for the "
    "whole window, and reports a Wilson 95% interval. This since-GW8 fair "
    "estimate is the only rank shown for the AI.")

def render_rank_section(est, ai_total, start_gw, through_gw):
    import streamlit as st

    st.markdown("#### Rank")
    st.markdown(estimate_text(est, ai_total, start_gw, through_gw))
    sample = sample_text(est)
    if sample:
        st.caption(sample)
    st.caption(METHODOLOGY)
