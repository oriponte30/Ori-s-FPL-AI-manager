"""Rebuild a squad from a screenshot of an FPL pitch (the app, the website or a shared image).

Framework-free. Two steps: `read_boxes(image_bytes)` runs OCR and returns the text boxes; `read_squad(boxes, players, xp)` finds the player names
among them, works out who starts and who is on the bench, and who wears the armband. Anything it cannot read is simply left out, so the squad
can come back with empty slots for the user to fill from the transfer market."""
from __future__ import annotations

import difflib
import io
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from . import config as C
from .lineup import best_lineup, formation_ok, normalize_lineup
from .squad import Squad

POS_ORDER = ("GKP", "DEF", "MID", "FWD")
LIMIT = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}
MAX_SIDE = 1800                                           # larger screenshots are shrunk before OCR (faster, no worse)
_engine = None


@dataclass
class Box:
    text: str
    cx: float
    cy: float
    w: float
    h: float


@dataclass
class Result:
    ids: list = field(default_factory=list)               # players recognised (at most 15)
    info: dict = field(default_factory=dict)              # pid -> {order, is_cap, is_vice}
    vacancies: list = field(default_factory=list)         # [{'order', 'pos'}] slots left empty
    bench_read: bool = False                              # the XI / bench split came from the picture
    captain_read: bool = False
    extra: int = 0                                        # recognised names that did not fit the squad rules

    @property
    def complete(self) -> bool:
        return len(self.ids) == C.SQUAD_SIZE and not self.vacancies


# ---- OCR -------------------------------------------------------------------------------------------------------
def read_boxes(data: bytes) -> list[Box]:
    """Every piece of text in the image with its centre and size."""
    global _engine
    import numpy as np
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR

    img = Image.open(io.BytesIO(data)).convert("RGB")
    if max(img.size) > MAX_SIDE:
        k = MAX_SIDE / max(img.size)
        img = img.resize((int(img.width * k), int(img.height * k)))
    if _engine is None:
        _engine = RapidOCR()
    res, _ = _engine(np.array(img))
    boxes = []
    for pts, text, conf in res or []:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        boxes.append(Box(str(text), sum(xs) / 4, sum(ys) / 4, max(xs) - min(xs), max(ys) - min(ys)))
    return boxes


# ---- finding the names ---------------------------------------------------------------------------------------------
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def _index(players) -> dict:
    idx: dict = {}
    for pid, name in players["web_name"].items():
        idx.setdefault(norm(name), []).append(int(pid))
    return idx


def _candidates(text: str) -> list[str]:
    out = [text, re.sub(r"\d+", " ", text)] + re.split(r"[\s/|]+", text)
    seen, res = set(), []
    for t in out:
        n = norm(t)
        if len(n) >= 3 and not n.isdigit() and n not in seen:
            seen.add(n)
            res.append(n)
    return res


def _match(text: str, idx: dict, names: list) -> tuple[list, float] | None:
    best = None
    for n in _candidates(text):
        if n in idx:
            return idx[n], 1.0
        if len(n) < 4:
            continue                                        # three letters or fewer must match exactly: too many near-misses otherwise
        cut = 0.84 if len(n) >= 5 else 0.75                 # a short name tolerates one wrong letter
        close = [(difflib.SequenceMatcher(None, n, m).ratio(), m) for m in difflib.get_close_matches(n, names, n=4, cutoff=cut) if len(m) >= 4]
        if close:
            top = max(r for r, _ in close)
            if best is None or top > best[1]:               # ties (an 'l' that could be the 'i' of Isak or the 'S' of Saka) stay candidates
                best = ([i for r, m in close if r >= top - 0.02 for i in idx[m]], top)
    return best


def _rows(items: list) -> list[list]:
    """Group matched boxes into pitch rows by height (items: [(box, ids)]) -> rows from top to bottom, left to right."""
    if not items:
        return []
    items = sorted(items, key=lambda t: t[0].cy)
    hs = sorted(t[0].h for t in items)
    gap = max(1.8 * hs[len(hs) // 2], 12)
    rows, cur = [], [items[0]]
    for it in items[1:]:
        if it[0].cy - cur[-1][0].cy > gap:
            rows.append(cur)
            cur = []
        cur.append(it)
    rows.append(cur)
    return [sorted(r, key=lambda t: t[0].cx) for r in rows]


def _is(text: str, letters: str) -> bool:
    return re.sub(r"[^A-Za-z©]", "", text).upper() in (letters, "©" if letters == "C" else letters)


def _armband(boxes: list, placed: dict, letter: str):
    """The player a lone 'C' / 'V' badge sits on (the closest name to the badge, badge above or beside the name)."""
    best = None
    for b in boxes:
        if len(b.text.strip("() ")) > 2 or not _is(b.text, letter):
            continue
        for pid, nb in placed.items():
            dy = nb.cy - b.cy
            dx = abs(nb.cx - b.cx)
            if -0.5 * nb.h < dy < 7 * nb.h and dx < 2.2 * max(nb.w, 40):
                d = dx + abs(dy)
                if best is None or d < best[0]:
                    best = (d, pid)
    return best[1] if best else None


# ---- from names to a squad -------------------------------------------------------------------------------------------
def read_squad(boxes: list[Box], players, xp: dict) -> Result:
    idx = _index(players)
    names = list(idx)
    pos_of = players["position"].to_dict()
    pct = players["selected_by_percent"].to_dict() if "selected_by_percent" in players.columns else {}

    found = []                                              # (box, [candidate ids])
    score: dict = {}                                        # id(box) -> how sure the match is (1 = exact)
    for b in boxes:
        m = _match(b.text, idx, names)
        if m:
            found.append((b, m[0]))
            score[id(b)] = m[1]
    rows = _rows(found)

    # a row is one position on the pitch: use the surest names in it to settle the ones that share a surname
    chosen: dict = {}                                       # pid -> box
    taken: Counter = Counter()
    pending = []
    for r_i, row in enumerate(rows):
        sure = Counter(pos_of[ids[0]] for _, ids in row if len(ids) == 1)
        top = sure.most_common(1)[0] if sure else None
        pure = bool(top) and top[1] >= 2 and top[1] / sum(sure.values()) >= 0.75
        for box, ids in row:
            if len(ids) == 1:
                pid = ids[0]
            else:
                pool = [i for i in ids if pos_of[i] == top[0]] if pure else []
                if len(pool) == 1:
                    pid = pool[0]
                else:
                    pending.append((box, pool or ids))
                    continue
            if pid not in chosen:
                chosen[pid] = (r_i, box)
                taken[pos_of[pid]] += 1
    for box, pool in pending:                               # still ambiguous: a position the squad still needs, then the more popular player
        pool = [i for i in pool if i not in chosen and taken[pos_of[i]] < LIMIT[pos_of[i]]] or [i for i in pool if i not in chosen]
        if pool:
            pid = max(pool, key=lambda i: float(pct.get(i, 0.0)))
            r_i = min(range(len(rows)), key=lambda k: abs(rows[k][0][0].cy - box.cy))
            chosen[pid] = (r_i, box)
            taken[pos_of[pid]] += 1

    # the squad rules: 2 / 5 / 5 / 3 (extra recognitions are noise from the page, e.g. a name in a header)
    kept, extra, count = [], 0, Counter()
    for pid, (r_i, box) in sorted(chosen.items(), key=lambda kv: (-score.get(id(kv[1][1]), 1.0), kv[1][0], kv[1][1].cx)):
        p = pos_of[pid]
        if count[p] < LIMIT[p] and len(kept) < C.SQUAD_SIZE:
            count[p] += 1
            kept.append(pid)
        else:
            extra += 1
    kept.sort(key=lambda i: (chosen[i][0], chosen[i][1].cx))
    placed = {pid: chosen[pid][1] for pid in kept}
    row_of = {pid: chosen[pid][0] for pid in kept}

    res = Result(ids=kept, extra=extra)
    res.info, res.vacancies, res.bench_read = _lineup(kept, row_of, rows, pos_of, xp)
    cap, vice = _armband(boxes, placed, "C"), _armband(boxes, placed, "V")
    xi = [i for i, v in res.info.items() if v["order"] <= 11]
    if cap in xi:
        res.captain_read = True
        for i in res.info:
            res.info[i]["is_cap"] = i == cap
    if vice in xi and vice != cap:
        for i in res.info:
            res.info[i]["is_vice"] = i == vice
    normalize_lineup(res.info, xp)
    return res


def _lineup(ids, row_of, rows, pos_of, xp):
    """-> (info, vacancies, bench_read). A full squad uses the XI / bench split of the picture when it makes sense, else the best XI."""
    layout = ([("GKP", 1)] + [("DEF", o) for o in range(2, 6)] + [("MID", o) for o in range(6, 10)]
              + [("FWD", o) for o in (10, 11)] + [("GKP", 12), ("DEF", 13), ("MID", 14), ("FWD", 15)])
    if len(ids) == C.SQUAD_SIZE:
        last = max(row_of.values())
        bench = [i for i in ids if row_of[i] == last]
        xi = [i for i in ids if i not in bench]
        if last > 0 and len(bench) == 4 and len(xi) == 11:
            gk = [i for i in bench if pos_of[i] == "GKP"]
            rest = [i for i in bench if pos_of[i] != "GKP"]
            ordered = sorted(xi, key=lambda i: (POS_ORDER.index(pos_of[i]), row_of[i]))
            info = {i: {"order": n + 1, "is_cap": False, "is_vice": False} for n, i in enumerate(ordered)}
            for n, i in enumerate(gk + rest):
                info[i] = {"order": 12 + n, "is_cap": False, "is_vice": False}
            if formation_ok({i: v["order"] for i, v in info.items()}, pos_of):
                return info, [], True
        return best_lineup(list(ids), pos_of, xp), [], False
    # not everyone was read: put who we have into the usual 4-4-2 layout and leave the rest as empty slots
    slots = {p: [o for q, o in layout if q == p] for p in POS_ORDER}
    info = {}
    for pid in sorted(ids, key=lambda i: (row_of[i], i)):
        info[pid] = {"order": slots[pos_of[pid]].pop(0), "is_cap": False, "is_vice": False}
    return info, [{"order": o, "pos": p} for p in POS_ORDER for o in slots[p]], False


def to_squad(res: Result, players, bank: float, like: Squad | None = None) -> Squad:
    """A Squad from the reading. Prices are today's (a screenshot has no purchase prices); chips and free transfers carry over from `like`."""
    cost = players["now_cost"].to_dict()
    s = Squad(ids=list(res.ids), info={i: dict(v) for i, v in res.info.items()}, selling={i: float(cost[i]) for i in res.ids},
              bank=round(float(bank), 1), baseline_ids=list(res.ids) if res.complete else [],
              vacancies=sorted(res.vacancies, key=lambda v: v["order"]),
              chips_used=list(like.chips_used) if like else [], active_chip=like.active_chip if like else None,
              ft_estimate=like.ft_estimate if like else 1)
    s.attach(players)
    s.save_snapshot()
    return s
