"""Small dark, colourful SVG charts (no chart library): a multi-line chart for cumulative points and a grouped bar chart."""
from __future__ import annotations

import uuid

import streamlit as st

from .components import esc

PALETTE = ["#4cc9f0", "#ff6b81", "#a78bfa", "#fbbf24", "#34d399", "#f472b6", "#fb923c"]
AI_COLOR, ME_COLOR = "#4cc9f0", "#ff6b81"


def _nice_max(v: float) -> tuple[float, float]:
    """(axis maximum, tick step) with 4 or 5 round ticks."""
    v = max(float(v), 1.0)
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if v / step <= 5:
            return step * (int(v / step) + (0 if v % step == 0 else 1)), step
    return v, v / 4


def color_for(name: str, i: int) -> str:
    if name == "The AI":
        return AI_COLOR
    if "(you)" in name:
        return ME_COLOR
    return PALETTE[(i + 2) % len(PALETTE)]


def _frame(w, h, left, top, right, bottom, ymax, step, unit=""):
    grid, ticks = [], int(round(ymax / step))
    for k in range(ticks + 1):
        y = top + (h - top - bottom) * (1 - k / ticks)
        grid.append(f"<line x1='{left}' x2='{w - right}' y1='{y:.1f}' y2='{y:.1f}' class='cg'/>"
                    f"<text x='{left - 8}' y='{y + 4:.1f}' class='cy' text-anchor='end'>{k * step:g}{unit}</text>")
    return "".join(grid)


def line_chart(series: dict, labels: list, title: str = "", subtitle: str = "") -> None:
    """series: {name: [values per label]} (cumulative totals work best)."""
    n = len(labels)
    if not series or n == 0:
        return
    uid = uuid.uuid4().hex[:6]
    w, h, left, top, right, bottom = (420 if st.session_state.get("phone") else 640), 300, 44, 26, 64, 38
    ymax, step = _nice_max(max(max(v) if v else 0 for v in series.values()) * 1.04)
    xs = [left + (w - left - right) * (i / (n - 1) if n > 1 else 0.5) for i in range(n)]

    def ypos(v):
        return top + (h - top - bottom) * (1 - v / ymax)

    defs, body, legend = [], [], []
    for idx, (name, vals) in enumerate(series.items()):
        col = color_for(name, idx)
        pts = [(xs[i], ypos(v)) for i, v in enumerate(vals)]
        defs.append(f"<linearGradient id='a{uid}{idx}' x1='0' y1='0' x2='0' y2='1'><stop offset='0' stop-color='{col}' stop-opacity='.35'/>"
                    f"<stop offset='1' stop-color='{col}' stop-opacity='0'/></linearGradient>")
        if len(pts) > 1:
            path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
            area = path + f" L{pts[-1][0]:.1f},{h - bottom} L{pts[0][0]:.1f},{h - bottom} Z"
            body.append(f"<path d='{area}' fill='url(#a{uid}{idx})'/>")
            body.append(f"<path d='{path}' fill='none' stroke='{col}' stroke-width='3.2' stroke-linecap='round' stroke-linejoin='round' "
                        f"filter='url(#g{uid})'/>")
        for i, (x, y) in enumerate(pts):
            body.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='5' fill='#0b1220' stroke='{col}' stroke-width='2.6'>"
                        f"<title>{esc(name)} · {esc(labels[i])}: {vals[i]:g}</title></circle>")
        lx, ly = pts[-1]
        body.append(f"<rect x='{lx + 9:.1f}' y='{ly - 11:.1f}' width='44' height='22' rx='11' fill='{col}'/>"
                    f"<text x='{lx + 31:.1f}' y='{ly + 4.5:.1f}' class='cv' text-anchor='middle'>{vals[-1]:g}</text>")
        legend.append(f"<span class='lgd'><i style='background:{col};box-shadow:0 0 10px {col}'></i>{esc(name)}</span>")
    xl = "".join(f"<text x='{x:.1f}' y='{h - 12}' class='cx' text-anchor='middle'>{esc(labels[i])}</text>" for i, x in enumerate(xs))
    svg = (f"<svg viewBox='0 0 {w} {h}' role='img' class='csvg'><defs>{''.join(defs)}"
           f"<filter id='g{uid}' x='-5%' y='-20%' width='110%' height='140%'><feGaussianBlur stdDeviation='3' result='b'/>"
           f"<feMerge><feMergeNode in='b'/><feMergeNode in='SourceGraphic'/></feMerge></filter></defs>"
           f"{_frame(w, h, left, top, right, bottom, ymax, step)}{xl}{''.join(body)}</svg>")
    head = (f"<div class='ch-t'>{esc(title)}</div>" if title else "") + (f"<div class='ch-s'>{esc(subtitle)}</div>" if subtitle else "")
    st.markdown(f"<div class='chart-card'>{head}<div class='lgds'>{''.join(legend)}</div>{svg}</div>", unsafe_allow_html=True)


def bar_chart(groups: list, series_names: list, colors: list, title: str = "", subtitle: str = "") -> None:
    """groups: [(label, [value per series])] -> grouped rounded bars with the value on top."""
    if not groups:
        return
    uid = uuid.uuid4().hex[:6]
    w, h, left, top, right, bottom = (420 if st.session_state.get("phone") else 640), 280, 44, 30, 16, 38
    ymax, step = _nice_max(max(max(v) for _, v in groups) * 1.08)
    m = len(series_names)
    slot = (w - left - right) / len(groups)
    bw = min(46, slot * 0.7 / m)
    defs = "".join(f"<linearGradient id='b{uid}{k}' x1='0' y1='0' x2='0' y2='1'><stop offset='0' stop-color='{c}'/>"
                   f"<stop offset='1' stop-color='{c}' stop-opacity='.45'/></linearGradient>" for k, c in enumerate(colors))
    body = []
    for gi, (label, vals) in enumerate(groups):
        cx = left + slot * (gi + 0.5)
        x0 = cx - bw * m / 2 - (m - 1) * 3
        for k, v in enumerate(vals):
            x = x0 + k * (bw + 6)
            y = top + (h - top - bottom) * (1 - v / ymax)
            hh = max(h - bottom - y, 1)
            body.append(f"<rect x='{x:.1f}' y='{y:.1f}' width='{bw:.1f}' height='{hh:.1f}' rx='7' fill='url(#b{uid}{k})'>"
                        f"<title>{esc(series_names[k])} · {esc(label)}: {v:g}</title></rect>"
                        f"<text x='{x + bw / 2:.1f}' y='{y - 7:.1f}' class='cv2' text-anchor='middle'>{v:g}</text>")
        body.append(f"<text x='{cx:.1f}' y='{h - 12}' class='cx' text-anchor='middle'>{esc(label)}</text>")
    legend = "".join(f"<span class='lgd'><i style='background:{c};box-shadow:0 0 10px {c}'></i>{esc(n)}</span>" for n, c in zip(series_names, colors))
    svg = (f"<svg viewBox='0 0 {w} {h}' role='img' class='csvg'><defs>{defs}</defs>"
           f"{_frame(w, h, left, top, right, bottom, ymax, step)}{''.join(body)}</svg>")
    head = (f"<div class='ch-t'>{esc(title)}</div>" if title else "") + (f"<div class='ch-s'>{esc(subtitle)}</div>" if subtitle else "")
    st.markdown(f"<div class='chart-card'>{head}<div class='lgds'>{legend}</div>{svg}</div>", unsafe_allow_html=True)
