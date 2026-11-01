"""Rebuilding a squad from a screenshot: the matching logic (no OCR needed) and one real OCR round trip on a synthetic pitch."""
import io
import os

import pandas as pd
import pytest

from core import screenshot as S
from core.screenshot import Box

NAMES = {"GKP": ["Raya", "Pickford", "Verbruggen", "Henderson"], "DEF": ["Gabriel", "Trent", "Saliba", "Timber", "Robinson", "Gvardiol", "Munoz"],
         "MID": ["Salah", "Palmer", "Saka", "Mbeumo", "Gordon", "Eze", "Foden"], "FWD": ["Haaland", "Isak", "Watkins", "Silva", "Wood"]}


@pytest.fixture(scope="module")
def pl():
    rows, pid = [], 1
    for pos, ns in NAMES.items():
        for n in ns:
            rows.append(dict(id=pid, web_name=n, position=pos, team=pid % 20 + 1, now_cost=5.0 + pid % 8, selected_by_percent=float(pid)))
            pid += 1
    rows.append(dict(id=pid, web_name="Silva", position="MID", team=3, now_cost=6.0, selected_by_percent=30.0))   # same surname, other position
    return pd.DataFrame(rows).set_index("id", drop=False)


def _boxes(rows, bench, extra=()):
    out, y = [], 100
    for row in rows:
        for k, nm in enumerate(row):
            out.append(Box(nm, 100 * (k + 1), y, 80, 24))
            out.append(Box("ARS (H)", 100 * (k + 1), y + 30, 80, 20))
        y += 200
    y += 60
    for k, nm in enumerate(bench):
        out.append(Box(nm, 100 * (k + 1), y, 80, 24))
    return out + list(extra)


XI = [["Raya"], ["Gabriel", "Trent", "Saliba", "Timber"], ["Salah", "Palmer", "Saka", "Mbeumo"], ["Haaland", "Isak"]]
BENCH = ["Henderson", "Robinson", "Eze", "Silva"]


def test_full_squad_with_bench_split_and_ambiguous_surname(pl):
    xp = {i: float(i) for i in pl.index}
    r = S.read_squad(_boxes(XI, BENCH), pl, xp)
    assert r.complete and r.bench_read and len(r.ids) == 15
    names = {pl.at[i, "web_name"]: v["order"] for i, v in r.info.items()}
    assert [n for n, o in names.items() if o > 11] == ["Henderson", "Robinson", "Eze", "Silva"] or set(n for n, o in names.items() if o > 11) == set(BENCH)
    silva = next(i for i in r.ids if pl.at[i, "web_name"] == "Silva")
    assert pl.at[silva, "position"] == "FWD"                              # the bench already holds three outfielders at the other positions
    assert sum(v["is_cap"] for v in r.info.values()) == 1 and sum(v["is_vice"] for v in r.info.values()) == 1


def test_ocr_typos_and_noise_are_tolerated(pl):
    xp = {i: 1.0 for i in pl.index}
    noisy = [["Rava"], ["Gabrie1", "Trent", "Salibaa", "Timber"], ["Salah", "Palmer", "Saka", "Mbeumo"], ["Haaland", "lsak"]]
    r = S.read_squad(_boxes(noisy, BENCH, extra=[Box("Gameweek 8", 400, 20, 200, 30), Box("£5.5m", 300, 40, 60, 20)]), pl, xp)
    assert r.complete


def test_partial_reading_leaves_empty_slots_in_the_right_positions(pl):
    xp = {i: 1.0 for i in pl.index}
    r = S.read_squad(_boxes(XI, ["Henderson", "Robinson"]), pl, xp)
    assert len(r.ids) == 13 and not r.complete
    assert sorted(v["pos"] for v in r.vacancies) == ["FWD", "MID"]
    sq = S.to_squad(r, pl, bank=1.5)
    assert len(sq.vacancies) == 2 and sq.bank == 1.5 and sorted(sq.ids) == sorted(r.ids)
    assert all(1 <= v["order"] <= 15 for v in sq.info.values())


def test_names_that_are_not_players_give_nothing(pl):
    assert S.read_squad([Box("Settings", 10, 10, 50, 20), Box("Transfers", 10, 40, 50, 20)], pl, {}).ids == []


def test_extra_names_beyond_the_squad_rules_are_ignored(pl):
    xp = {i: 1.0 for i in pl.index}
    r = S.read_squad(_boxes(XI, BENCH, extra=[Box("Gordon", 300, 20, 80, 24), Box("Foden", 500, 20, 80, 24), Box("Wood", 700, 20, 80, 24)]), pl, xp)
    assert len(r.ids) == 15 and r.extra >= 1


def _png(pl):
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 26)
    img = Image.new("RGB", (900, 1300), (60, 140, 70))
    d = ImageDraw.Draw(img)
    y = 130
    for row in XI:
        for k, nm in enumerate(row):
            x = 900 * (k + 1) / (len(row) + 1)
            d.rounded_rectangle((x - 70, y + 5, x + 70, y + 40), 8, fill=(20, 20, 20))
            d.text((x, y + 22), nm, font=f, fill="white", anchor="mm")
        y += 230
    for k, nm in enumerate(BENCH):
        x = 900 * (k + 1) / 5
        d.rounded_rectangle((x - 70, y + 65, x + 70, y + 100), 8, fill=(20, 20, 20))
        d.text((x, y + 82), nm, font=f, fill="white", anchor="mm")
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def test_real_ocr_round_trip(pl):
    pytest.importorskip("rapidocr_onnxruntime")
    if not os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        pytest.skip("no font to draw the test image")
    r = S.read_squad(S.read_boxes(_png(pl)), pl, {i: 1.0 for i in pl.index})
    assert r.complete and r.bench_read


def test_phone_mode_card_list_replaces_the_table():
    from ui.components import card_list, pretty_table
    df = pd.DataFrame([{"#": 1, "Manager": "The AI", "GW8": 62, "Gap": 4.0}, {"#": 2, "Manager": "You", "GW8": 58, "Gap": -4.0}])
    html = card_list(df, signed=("Gap",), row_class=lambda r: "me" if r["Manager"] == "You" else "")
    assert html.count("class='mcard") == 2 and "1 · The AI" in html and "+4.0" in html and "-4.0" in html and "<table" not in html
    assert "<table" in pretty_table(df)


def test_phone_mode_is_switched_on_for_phones_and_import_banner_is_on_my_squad():
    import os
    from streamlit.testing.v1 import AppTest
    import tests.fake_env as fake_env
    t = AppTest.from_file(os.path.join(os.path.dirname(__file__), "run_fake_app.py"), default_timeout=180)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    assert any("Import your team from a screenshot" in m.value for m in t.markdown)       # the banner is on My Squad
    assert any(tg.label == "📱 Phone mode" for tg in t.toggle)
    t.toggle(key="phone").set_value(True).run()
    assert not t.exception, t.exception
    t.session_state["page"] = "🏆 Beat the AI"
    t.run()
    assert not t.exception, t.exception
