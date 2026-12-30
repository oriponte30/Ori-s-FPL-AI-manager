"""Bot League weekly share card (1080x1080 PNG, Instagram-ready).
Facts only: table, weekly winner, start-GW label."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

BG = (13, 17, 23)
FG = (240, 246, 252)
ACCENT = (63, 185, 80)
MUTED = (139, 148, 158)


def _font(size, bold=False):
    names = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
             if bold else
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            pass
    return ImageFont.load_default()


def render_league_card(data):
    img = Image.new("RGB", (1080, 1080), BG)
    d = ImageDraw.Draw(img)
    d.text((64, 56), "BOT LEAGUE", font=_font(72, True), fill=FG)
    d.text((64, 148), data.get("label", ""), font=_font(30), fill=MUTED)
    y = 240
    winner = data.get("weekly_winner")
    if winner:
        who = ", ".join(winner["bots"])
        d.text((64, y), f"GW{winner["gw"]} winner: {who} ({winner["points"]} pts)", font=_font(40, True), fill=ACCENT)
        y += 84
    for row in data.get("table") or []:
        move = row.get("movement") or 0
        arrow = "^" if move > 0 else ("v" if move < 0 else "-")
        gw_pts = row.get("gw_points")
        line = f"{row["rank"]}. {row["name"]}  {row["total_points"]} pts"
        if gw_pts is not None:
            line += f"  (GW {gw_pts})"
        line += f"  {arrow}{abs(move)}"
        d.text((64, y), line, font=_font(44), fill=FG)
        y += 76
    d.text((64, 980), "Sealed before the deadline. Revealed at the deadline.", font=_font(30), fill=MUTED)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
