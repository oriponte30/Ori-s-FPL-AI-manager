"""Squad editing rules (swap, transfer, captain...) as a plain object, no Streamlit. Fully unit-testable."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import config as C
from .lineup import formation_ok, normalize_lineup


@dataclass
class Squad:
    ids: list = field(default_factory=list)
    info: dict = field(default_factory=dict)         # pid -> {order, is_cap, is_vice}
    selling: dict = field(default_factory=dict)      # pid -> selling price (GBP m)
    bank: float = 0.0
    baseline_ids: list = field(default_factory=list)
    vacancies: list = field(default_factory=list)    # [{'order': int, 'pos': 'DEF'}]
    chips_used: list = field(default_factory=list)   # [(name, event)]
    active_chip: str | None = None
    ft_estimate: int = 1                             # estimated free transfers for the next deadline
    already_made: int = 0                            # transfers already made for the next deadline
    picks_gw: int | None = None
    _snapshot: dict = field(default_factory=dict, repr=False)

    # ---- construction / reset ------------------------------------------------------------------
    @classmethod
    def from_team(cls, data: dict, next_gw: int) -> "Squad":
        code = {"wildcard": "WC", "freehit": "FH", "3xc": "TC", "bboost": "BB"}
        chip = next((code[n] for n, ev in data["chips_used"] if ev == next_gw and n in code), None)
        s = cls(ids=list(data["ids"]), info=copy.deepcopy(data["info"]), selling=dict(data["selling"]),
                bank=float(data["bank"]), baseline_ids=list(data["ids"]), chips_used=list(data["chips_used"]),
                active_chip=chip, ft_estimate=int(data.get("ft_estimate", 1)),
                already_made=int(data.get("already_made", 0)), picks_gw=data.get("picks_gw"))
        s.save_snapshot()
        return s

    @classmethod
    def new_draft(cls, budget: float = 100.0) -> "Squad":
        """An empty 15-slot squad to build from scratch — no linked FPL team ID needed.

        Lays out a standard starting formation (1 GKP / 4 DEF / 4 MID / 2 FWD on the pitch, the rest on the
        bench) as empty vacancies, so the usual "pick a replacement" flow (➕ slots, the market page) fills
        them in one at a time, exactly as it does for a real squad after a sale.
        """
        layout = ([("GKP", 1)] + [("DEF", o) for o in range(2, 6)] + [("MID", o) for o in range(6, 10)]
                  + [("FWD", o) for o in (10, 11)] + [("GKP", 12), ("DEF", 13), ("MID", 14), ("FWD", 15)])
        vacancies = [{"order": o, "pos": p} for p, o in layout]
        s = cls(ids=[], info={}, selling={}, bank=round(float(budget), 1), baseline_ids=[], vacancies=vacancies,
                chips_used=[], active_chip=None, ft_estimate=1, already_made=0, picks_gw=None)
        s.save_snapshot()
        return s

    def mark_as_baseline(self) -> None:
        """Treat the current squad as the starting point: no transfers counted, 'Reset' returns here.

        Used once a from-scratch draft is fully built (by hand or by auto_build_squad) — it was never a real
        FPL transfer history to compare against, so counting all 15 signings as "transfers made" would be wrong.
        """
        self.baseline_ids = list(self.ids)
        self.save_snapshot()

    def save_snapshot(self):
        self._snapshot = {k: copy.deepcopy(getattr(self, k)) for k in
                          ("ids", "info", "selling", "bank", "vacancies", "active_chip")}

    def reset(self):
        for k, v in self._snapshot.items():
            setattr(self, k, copy.deepcopy(v))

    def copy(self) -> "Squad":
        return copy.deepcopy(self)

    # ---- derived ----------------------------------------------------------------------------------
    @property
    def free_left(self) -> int:
        return max(0, self.ft_estimate - self.already_made)

    def transfers_made(self) -> int:
        """New players compared with the squad you started this session with."""
        return len(set(self.ids) - set(self.baseline_ids))

    def hit_cost(self, free_left: int | None = None) -> int:
        if self.active_chip in ("WC", "FH"):
            return 0
        fl = self.free_left if free_left is None else free_left
        return max(0, self.transfers_made() - fl) * C.HIT_COST

    def value(self, players) -> float:
        return sum(self.selling.get(i, players.at[i, "now_cost"]) for i in self.ids)

    def club_count(self, team, ids=None) -> int:
        return sum(1 for i in (self.ids if ids is None else ids) if self._team[i] == team)

    def attach(self, players):
        """Give the squad quick access to team / position / score lookups."""
        self._team = players["team"].to_dict()
        self._pos = players["position"].to_dict()
        self._cost = players["now_cost"].to_dict()
        return self

    def _norm(self, score):
        normalize_lineup(self.info, score)

    # ---- actions: each returns (ok, message) -------------------------------------------------------
    def swap(self, src: int, tgt: int, score: dict) -> tuple[bool, str]:
        trial = {i: dict(v) for i, v in self.info.items()}
        o_src, o_tgt = trial[src]["order"], trial[tgt]["order"]
        trial[src]["order"], trial[tgt]["order"] = o_tgt, o_src
        strict = not self.vacancies
        if not formation_ok({i: v["order"] for i, v in trial.items()}, self._pos, strict=strict):
            return False, "That swap would give an invalid formation."
        # the armband follows the shirt: a captain sent to the bench hands it to the player coming on
        for out_id, in_id, out_old, in_old in ((src, tgt, o_src, o_tgt), (tgt, src, o_tgt, o_src)):
            if out_old <= 11 < in_old:
                for flag in ("is_cap", "is_vice"):
                    if trial[out_id][flag]:
                        trial[out_id][flag] = False
                        trial[in_id][flag] = True
        normalize_lineup(trial, score)
        self.info = trial
        return True, "Swapped."

    def valid_swap_targets(self, src: int) -> set:
        out = set()
        for tgt in self.ids:
            if tgt == src:
                continue
            trial = {i: v["order"] for i, v in self.info.items()}
            trial[src], trial[tgt] = trial[tgt], trial[src]
            if formation_ok(trial, self._pos, strict=not self.vacancies):
                out.add(tgt)
        return out

    def transfer_out(self, pid: int, score: dict) -> tuple[bool, str]:
        if pid not in self.ids:
            return False, "Player not in your squad."
        self.vacancies.append({"order": self.info[pid]["order"], "pos": self._pos[pid]})
        self.bank = round(self.bank + self.selling.get(pid, self._cost[pid]), 1)
        self.ids.remove(pid)
        self.selling.pop(pid, None)
        self.info.pop(pid, None)
        self._norm(score)
        return True, "Sold."

    def can_afford(self, in_id: int, out_id: int | None = None) -> float:
        """Bank left after the move (negative = can't afford)."""
        gain = self.selling.get(out_id, self._cost.get(out_id, 0.0)) if out_id is not None else 0.0
        return round(self.bank + gain - self._cost[in_id], 1)

    def check_in(self, in_id: int, out_id: int | None = None, allow_over: bool = False) -> tuple[bool, str]:
        """Can this player be brought in (optionally replacing out_id)? Pure check, no changes.
        allow_over: a move that costs more than the bank is allowed (the squad is then flagged as over budget)."""
        if in_id in self.ids:
            return False, "Already in your squad."
        rest = [i for i in self.ids if i != out_id]
        if self.club_count(self._team[in_id], rest) >= C.CLUB_LIMIT:
            return False, f"You can't have more than {C.CLUB_LIMIT} players from the same club."
        if out_id is not None and self._pos[out_id] != self._pos[in_id]:
            return False, f"Pick a {self._pos[in_id]} to replace."
        if not allow_over and self.can_afford(in_id, out_id) < -1e-9:
            return False, f"Over budget by £{abs(self.can_afford(in_id, out_id)):.1f}m."
        return True, ""

    def transfer_in(self, pid: int, score: dict, allow_over: bool = False) -> tuple[bool, str]:
        """Fill an empty slot of the player's position."""
        vac = next((v for v in self.vacancies if v["pos"] == self._pos[pid]), None)
        if vac is None:
            return False, f"No empty {self._pos[pid]} slot. Sell a {self._pos[pid]} first, or use Replace."
        ok, msg = self.check_in(pid, allow_over=allow_over)
        if not ok:
            return False, msg
        self.ids.append(pid)
        self.info[pid] = {"order": vac["order"], "is_cap": False, "is_vice": False}
        self.vacancies.remove(vac)
        self.bank = round(self.bank - self._cost[pid], 1)
        self.selling[pid] = self._cost[pid]
        self._norm(score)
        return True, "Signed."

    def replace(self, out_id: int, in_id: int, score: dict, allow_over: bool = False) -> tuple[bool, str]:
        ok, msg = self.check_in(in_id, out_id, allow_over=allow_over)
        if not ok:
            return False, msg
        slot = self.info.pop(out_id)
        self.ids.remove(out_id)
        self.ids.append(in_id)
        self.bank = round(self.bank + self.selling.pop(out_id, self._cost[out_id]) - self._cost[in_id], 1)
        self.selling[in_id] = self._cost[in_id]
        self.info[in_id] = {"order": slot["order"], "is_cap": False, "is_vice": False}
        self._norm(score)
        return True, "Replaced."

    def set_captain(self, pid: int, score: dict) -> tuple[bool, str]:
        v = self.info.get(pid)
        if not v or v["order"] > 11:
            return False, "Only starters can captain."
        old = next((i for i, x in self.info.items() if x["is_cap"]), None)
        if old is not None and old != pid:
            self.info[old]["is_cap"] = False
            if v["is_vice"]:                      # swap armband and vice
                self.info[old]["is_vice"], v["is_vice"] = True, False
        v["is_cap"] = True
        self._norm(score)
        return True, "Captain set."

    def set_vice(self, pid: int, score: dict) -> tuple[bool, str]:
        v = self.info.get(pid)
        if not v or v["order"] > 11 or v["is_cap"]:
            return False, "Vice-captain must be a starter who isn't the captain."
        for x in self.info.values():
            x["is_vice"] = False
        v["is_vice"] = True
        return True, "Vice set."

    def apply_plan(self, ids, info, bank, selling, chip=None):
        self.ids, self.info, self.bank, self.selling = list(ids), copy.deepcopy(info), round(bank, 1), dict(selling)
        self.vacancies = []
        if chip in ("WC", "TC", "BB"):
            self.active_chip = chip
