"""A shareable picture of your lineup (PNG), drawn with Pillow - no network, no player photos."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350
POS_COLOR = {"GKP": (241, 196, 15), "DEF": (52, 152, 219), "MID": (46, 204, 113), "FWD": (231, 76, 60)}


def _font(size: int, bold: bool = False):
    names = (["DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"] if bold else ["DejaVuSans.ttf", "arial.ttf", "Arial.ttf"])
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                                    # very old Pillow
        return ImageFont.load_default()


def _center(d, xy, text, font, fill):
    w = d.textlength(text, font=font)
    d.text((xy[0] - w / 2, xy[1]), text, font=font, fill=fill)


def _fit(d, text, font_size, max_w, bold=True):
    size = font_size
    while size > 14:
        f = _font(size, bold)
        if d.textlength(text, font=f) <= max_w:
            return f
        size -= 2
    return _font(14, bold)


def team_card(players, info: dict, title: str, subtitle: str = "", footer: str = "", xp_label: str = "xP") -> bytes:
    """info: {player id: {'order', 'is_cap', 'is_vice'}} (orders 1-11 play, 12-15 bench). Returns PNG bytes."""
    img = Image.new("RGB", (W, H), (20, 90, 52))
    d = ImageDraw.Draw(img)
    for y in range(H):                                   # soft vertical gradient
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(24 + 18 * t), int(112 - 22 * t), int(62 - 10 * t)))
    stripe = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripe)
    for k in range(0, 1000, 130):
        sd.rectangle([0, 200 + k, W, 200 + k + 65], fill=(255, 255, 255, 14))
    img.paste(stripe, (0, 0), stripe)
    d = ImageDraw.Draw(img)
    line = (255, 255, 255)
    d.rectangle([60, 190, W - 60, 1010], outline=line, width=3)
    d.line([(60, 600), (W - 60, 600)], fill=line, width=3)
    d.ellipse([W / 2 - 90, 510, W / 2 + 90, 690], outline=line, width=3)
    d.rectangle([W / 2 - 230, 190, W / 2 + 230, 340], outline=line, width=3)
    d.rectangle([W / 2 - 230, 860, W / 2 + 230, 1010], outline=line, width=3)

    d.text((60, 52), title, font=_font(52, True), fill=(255, 255, 255))
    if subtitle:
        d.text((62, 122), subtitle, font=_font(30), fill=(214, 240, 224))

    order = sorted(info, key=lambda i: info[i]["order"])
    xi, bench = order[:11], order[11:]
    rows = {"GKP": [], "DEF": [], "MID": [], "FWD": []}
    for i in xi:
        rows[players.at[i, "position"]].append(i)
    ys = {"GKP": 880, "DEF": 740, "MID": 520, "FWD": 290}
    for pos, ids in rows.items():
        n = len(ids)
        for k, i in enumerate(ids):
            x = 60 + (W - 120) * (k + 1) / (n + 1)
            _player(d, x, ys[pos], players, i, info[i], xp_label)

    d.rounded_rectangle([60, 1040, W - 60, 1190], radius=24, fill=(16, 70, 42))
    d.text((84, 1052), "BENCH", font=_font(22, True), fill=(180, 220, 195))
    for k, i in enumerate(bench):
        x = 60 + (W - 120) * (k + 1) / (len(bench) + 1)
        _player(d, x, 1100, players, i, info[i], xp_label, small=True)
    if footer:
        d.rounded_rectangle([60, 1215, W - 60, 1300], radius=22, fill=(255, 255, 255))
        f = _fit(d, footer, 34, W - 160)
        _center(d, (W / 2, 1238), footer, f, (20, 90, 52))
    _center(d, (W / 2, 1312), "Ori's AI FPL manager", _font(22), (190, 225, 205))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _player(d, x, y, players, pid, meta, xp_label, small: bool = False):
    r = 30 if small else 40
    col = POS_COLOR.get(players.at[pid, "position"], (200, 200, 200))
    d.ellipse([x - r, y - r, x + r, y + r], fill=col, outline=(255, 255, 255), width=4)
    team = str(players.at[pid, "team_short"])
    _center(d, (x, y - (9 if small else 12)), team, _font(18 if small else 22, True), (20, 30, 40))
    name = str(players.at[pid, "web_name"])
    f = _fit(d, name, 26 if small else 30, 190)
    tw = d.textlength(name, font=f)
    d.rounded_rectangle([x - tw / 2 - 12, y + r + 6, x + tw / 2 + 12, y + r + 44], radius=10, fill=(255, 255, 255))
    _center(d, (x, y + r + 10), name, f, (30, 40, 50))
    xp = float(players.at[pid, "xp"]) if "xp" in players else 0.0
    _center(d, (x, y + r + 48), f"{xp:.1f} {xp_label}", _font(20), (230, 245, 236))
    if meta.get("is_cap") or meta.get("is_vice"):
        d.ellipse([x + r - 14, y - r - 6, x + r + 16, y - r + 24], fill=(255, 255, 255), outline=(20, 90, 52), width=3)
        _center(d, (x + r + 1, y - r - 2), "C" if meta.get("is_cap") else "V", _font(20, True), (20, 90, 52))
