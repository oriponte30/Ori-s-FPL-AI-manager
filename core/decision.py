"""Roll-vs-Transfer gatekeeper.

The optimiser answers "what is the best squad?". This module answers the question a good manager asks next:
"is it actually worth moving *this week*, how many of the moves, or should I bank the free transfer?"

Framework-free and deterministic: give it the model's player table, your squad, the optimiser's proposal and
your free transfers, get back a verdict and a plain-English explanation.

    from core.decision import evaluate_transfer_decision
    d = evaluate_transfer_decision(current_squad, proposed_squad, available_ft, players=out.df, next_gw=out.next_gw)
    d.execute      -> True ("Execute") / False ("Roll")
    d.action       -> "Execute" | "Roll"
    d.reason       -> the explanation (markdown)
    execute, why = d                      # also unpacks as a pair

THE MATHS
=========
Notation.  k = 1..H are the upcoming gameweeks (k = 1 is the next deadline), w_k = decay^(k-1) their weights,
f = free transfers available now, S a 15-man squad, T a set of transfers (|T| = m).

1.  Squad value over the horizon
        L_k(S) = best-XI xP in GW k  +  captain's extra (x2, x3 with Triple Captain)  +  bench_weight * bench xP
        V(S)   = sum_k  w_k * L_k(S)
    The XI is re-picked every gameweek, so a player only counts in the weeks where he would actually start.

2.  Hits
        hits(T) = 4 * max(0, m - f)
        net(T)  = V(S_T) - hits(T) - V(S_current)            <- the "net gain" of doing T now

3.  Free transfers carried into next week
        ft_next(T) = min(5, max(f - m, 0) + 1)               (rolling: m = 0  ->  min(5, f + 1))

4.  Flexibility value of the free transfers you keep
        M       = 1 + sum_events amp_e * intensity_e * exp(-lambda * (distance_e - 1))      (capped)
        F(n)    = base * M * (1 + g + g^2 + ... + g^(n-2))   for n >= 2, else 0           (g -> 0.95 as M grows)
    The first free transfer is "free" for everybody; each *banked* one is worth `base` (1.5-2 xP) with
    diminishing returns. Blank / double gameweeks within the next 2-4 weeks raise M exponentially as they get
    closer (and slow the diminishing returns), so the engine hoards transfers before schedule disruption.

5.  Continuation value of the *rest* of the plan (what rolling / executing only part of it sets up)
        Cont(T) = max(0,  sum_{k>=2} w_k [L_k(S_ideal) - L_k(S_T)]  -  4*max(0, |R| - ft_next(T))  -  rho*|R|)
    R = ideal-plan transfers not executed now. They are done next week with the transfers you banked, minus a
    small risk charge rho per delayed move.  The generic and plan-specific estimates measure the same thing, so
    they are not added:
        Flex(T) = max( F(ft_next(T)),  theta * Cont(T) )

6.  Score and decision
        Score(T) = V(S_T) - hits(T) - hit_risk*paid(T) + Flex(T)       Score(roll) = V(S_current) + Flex(roll)
    (paid(T) = max(0, m - f); hit_risk = 1 xP safety margin so a -4 hit must be beaten by more than 4 points.)
    Every subset of the proposed transfers is a candidate (partial execution, no hit if m <= f). A candidate must
        a) pass the fixture vetoes,            b) beat rolling:  Score(T) > Score(roll),
        c) be good enough:  net(T) >= threshold, where threshold = min_gain;
           it relaxes to a small noise floor when the free transfer would be lost anyway (bank already full).
    The best-scoring candidate wins. If none qualifies -> Roll.

7.  Fixture vetoes for the immediate gameweek (pair level: each outgoing player is matched with his replacement)
    Difficulty is POSITION-AWARE (1 easy .. 5 hard): for attackers it is how stingy the opponent's defence is (goals /
    xG conceded), for defenders and keepers how dangerous the opponent's attack is (goals / xG scored).
        Sell veto: out-player has an easy fixture (<= 2.3) unless he is injured/doubtful or the replacement is a
                   premium captaincy option (top-ranked next-GW xP).
        WAIT-A-WEEK (buy) veto: the target has no fixture, a hard one (>= 3.7), or his xP this week dips well below
                   his next two weeks (< 72% of the average) - AND he would not beat the player he replaces this week.
                   Then buying him now only wastes the transfer's best weeks, so the engine waits one gameweek (the free
                   transfer is banked, not lost). If the out-player can't play it never waits: you need a body now.
        A vetoed transfer can't be executed now, but it stays in the "ideal plan" so rolling gets credit
        for buying him next week after the hard fixture has passed. The explanation says which week to buy in.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import combinations

from . import config as C
from .lineup import best_xi

UNAVAILABLE_STATUS = ("i", "s", "u", "n")


# =============================================================================================================
# Parameters
# =============================================================================================================
@dataclass(frozen=True)
class GateParams:
    horizon: int = C.GATE_HORIZON
    decay: float = C.GATE_DECAY
    bench_weight: float = C.GATE_BENCH_WEIGHT
    flex_base: float = C.GATE_FLEX_BASE
    flex_gamma: float = C.GATE_FLEX_GAMMA
    min_gain: float = C.GATE_MIN_GAIN
    noise_floor: float = C.GATE_NOISE_FLOOR
    hit_risk: float = C.GATE_HIT_RISK
    realisation: float = C.GATE_DEFER_REALISATION
    defer_risk: float = C.GATE_DEFER_RISK
    green_fdr: float = C.GATE_GREEN_FDR      # FPL's own integer FDR thresholds (used only if no position-aware column)
    red_fdr: float = C.GATE_RED_FDR
    easy_pfdr: float = C.GATE_EASY_PFDR      # position-aware difficulty thresholds (1-5 scale, see core/model.py)
    hard_pfdr: float = C.GATE_HARD_PFDR
    dip_ratio: float = C.GATE_DIP_RATIO
    dip_min_xp: float = C.GATE_DIP_MIN_XP
    cap_rank: int = C.GATE_CAP_RANK
    cap_floor: float = C.GATE_CAP_FLOOR
    lookahead: int = C.GATE_LOOKAHEAD
    bgw_amp: float = C.GATE_BGW_AMP
    dgw_amp: float = C.GATE_DGW_AMP
    schedule_decay: float = C.GATE_SCHEDULE_DECAY
    mult_cap: float = C.GATE_MULT_CAP
    hit_cost: int = C.HIT_COST
    max_ft: int = C.MAX_FREE_TRANSFERS
    bgw_ref: float = 3.0            # starters blanking for a full-strength BGW
    dgw_team_ref: float = 6.0       # clubs doubling for a full-strength DGW
    gw1_tolerance: float = 0.0      # in-player may score this much less than the player he replaces and still pass
    buy_veto_needs_gw1_loss: bool = True   # False = strict: always veto a red-fixture purchase
    max_pairs: int = 10             # 2^10 subsets; beyond that the weakest pairs are ignored


# =============================================================================================================
# Result objects
# =============================================================================================================
@dataclass
class Option:
    label: str
    transfers: list                 # [(out_id, in_id)]
    hits: int
    horizon_xp: float               # V(S_T)
    net: float                      # V(S_T) - hits - V(current)
    flex: float
    score: float
    status: str                     # "chosen" | "eligible" | "vetoed: ..." | "below threshold" | "loses to rolling" | ...
    feasible: bool = True


@dataclass
class Decision:
    action: str                                   # "Execute" | "Roll"
    execute: bool
    summary: str                                  # one line
    reason: str                                   # multi-line markdown explanation
    transfers: list                               # [(out_id, in_id)] to make now (may be a subset of the proposal)
    deferred: list                                # proposed transfers NOT made now
    ids: list                                     # squad after the decision
    hits: int = 0
    free_transfers: int = 0
    ft_next: int = 0
    net_gain: float = 0.0                         # net(T) for the chosen move (0 when rolling)
    best_alternative_net: float | None = None     # net gain of the best executable move when we rolled
    flex_value: float = 0.0
    flex_multiplier: float = 1.0
    score_roll: float = 0.0
    score_chosen: float = 0.0
    current_xp: float = 0.0                       # V(current squad)
    proposed_xp: float = 0.0                      # V(full proposal)
    per_gw: list = field(default_factory=list)    # [{'gw','current','proposed','chosen'}]
    options: list = field(default_factory=list)   # [Option]
    vetoes: list = field(default_factory=list)    # [{'out','in','kind','reason'}]
    events: list = field(default_factory=list)    # blank/double gameweek findings
    flags: dict = field(default_factory=dict)

    def __iter__(self):                           # execute, reason = evaluate_transfer_decision(...)
        yield self.execute
        yield self.reason

    def __bool__(self):
        return self.execute


# =============================================================================================================
# Helpers
# =============================================================================================================
def _ids_of(x) -> list:
    return [int(i) for i in (x.ids if hasattr(x, "ids") else x)]


def pair_transfers(players, outs, ins, bank=None, selling=None) -> list:
    """Match every outgoing player with an incoming one of the SAME position -> [(out_id, in_id)].

    Without money information the worst outgoing xP is matched with the best incoming xP. With `bank`/`selling`
    the matching within each position is chosen so that as many transfers as possible are affordable on their own
    (then by standalone gain), which is what makes "do just the priority transfer this week" possible.
    Raises ValueError if the position counts don't match."""
    from itertools import permutations
    cols = [c for c in players.columns if c.startswith("xp_g")][:3] or ["xp"]
    plan = sum((C.HORIZON_DECAY ** k) * players[c] for k, c in enumerate(cols)).to_dict()
    pairs = []
    for pos in C.POS_REQUIRED:
        o = sorted([i for i in outs if players.at[i, "position"] == pos], key=lambda i: players.at[i, "xp"])
        n = sorted([i for i in ins if players.at[i, "position"] == pos], key=lambda i: -players.at[i, "xp"])
        if len(o) != len(n):
            raise ValueError(f"Proposed squad changes the number of {pos}s")
        if bank is not None and len(o) > 1 and len(o) <= 6:
            def sell(i):
                return float((selling or {}).get(i, players.at[i, "now_cost"]))

            def quality(perm):
                ok = [(plan[b] - plan[a]) for a, b in zip(o, perm)
                      if players.at[b, "now_cost"] <= sell(a) + bank + 1e-9]
                return (len(ok), sum(g for g in ok if g > 0), sum(plan[b] - plan[a] for a, b in zip(o, perm)))
            n = list(max(permutations(n), key=quality))
        pairs += list(zip(o, n))
    return pairs


def _popcount(x: int) -> int:
    return bin(x).count("1")


@dataclass
class _Opt:
    mask: int
    pairs: list
    ids: list
    per_gw: list           # unweighted L_k
    total: float           # V
    feasible: bool
    vetoes: list           # veto reasons among the pairs in this subset
    m: int
    hits: int
    ft_next: int


class _Engine:
    def __init__(self, players, cur_ids, prop_ids, f, bank, selling, chip, next_gw, params: GateParams):
        self.p = params
        self.df = players
        self.cur_ids = cur_ids
        self.cur_set = set(cur_ids)
        self.f = max(0, int(f))
        self.chip = chip
        self.next_gw = next_gw
        cols = [c for c in players.columns if c.startswith("xp_g")]
        self.H = max(1, min(params.horizon, len(cols)))
        # reliability-adjusted xP (a small haircut for rotation risk) when the model supplies it, plain xP otherwise
        self.xp = [self._series(players, k) for k in range(self.H)]
        self.raw = [players[f"xp_g{k + 1}"].to_dict() for k in range(self.H)]
        self.w = [params.decay ** k for k in range(self.H)]
        self.pos = players["position"].to_dict()
        self.team = players["team"].to_dict()
        self.cost10 = {i: int(round(c * 10)) for i, c in players["now_cost"].items()}
        sell = selling or {}
        self.sell10 = {i: int(round(float(sell.get(i, players.at[i, "now_cost"])) * 10)) for i in cur_ids}
        spend_prop = sum(self.sell10.get(i, self.cost10.get(i)) for i in prop_ids)
        self.budget10 = spend_prop if bank is None else int(round(float(bank) * 10)) + sum(self.sell10.values())
        self._lcache = {}

    @staticmethod
    def _series(players, k):
        x = players[f"xp_g{k + 1}"]
        r = f"risk_g{k + 1}"
        return ((x - players[r]).clip(lower=0.0) if r in players.columns else x).to_dict()

    # ---- squad value -----------------------------------------------------------------------------------
    def gw_points(self, ids, k):
        key = (k, frozenset(ids))
        v = self._lcache.get(key)
        if v is None:
            s = self.xp[k]
            xi, bench = best_xi(ids, self.pos, s)
            xs = [s.get(i, 0.0) for i in xi]
            chip = self.chip if k == 0 else None
            cap_extra = (2 if chip == "TC" else 1) * max(xs)
            bw = 1.0 if chip == "BB" else self.p.bench_weight
            v = sum(xs) + cap_extra + bw * sum(s.get(i, 0.0) for i in bench)
            self._lcache[key] = v
        return v

    def value(self, ids):
        per = [self.gw_points(ids, k) for k in range(self.H)]
        return per, sum(w * x for w, x in zip(self.w, per))

    def feasible(self, ids) -> bool:
        if len(ids) != C.SQUAD_SIZE or len(set(ids)) != C.SQUAD_SIZE:
            return False
        clubs, pos = {}, {}
        for i in ids:
            clubs[self.team[i]] = clubs.get(self.team[i], 0) + 1
            pos[self.pos[i]] = pos.get(self.pos[i], 0) + 1
        if max(clubs.values()) > C.CLUB_LIMIT or pos != C.POS_REQUIRED:
            return False
        spend = sum(self.sell10[i] if i in self.cur_set else self.cost10[i] for i in ids)
        return spend <= self.budget10

    # ---- availability / fixtures -------------------------------------------------------------------------
    def unavailable(self, i) -> bool:
        r = self.df.loc[i]
        avail = r["avail1"] if "avail1" in self.df.columns else float(r.get("chance_next", 100)) / 100.0
        return str(r["status"]) in UNAVAILABLE_STATUS or float(avail) < 0.75

    def nfix(self, i, k=0) -> int:
        col = f"nfix_g{k + 1}"
        if col in self.df.columns:
            return int(self.df.at[i, col])
        return int(self.df.at[i, "n_fixtures"]) if k == 0 and "n_fixtures" in self.df.columns else 1

    def fdr(self, i, k=0) -> float:
        """Difficulty of gameweek k+1 for THIS player (position-aware when the model supplies it)."""
        for col in (f"pfdr_g{k + 1}", f"fdrm_g{k + 1}", "fdr_g1" if k == 0 else None):
            if col and col in self.df.columns:
                return float(self.df.at[i, col])
        return 3.0

    def hard_fixture(self, i) -> bool:
        """Position-aware 'hard' (>= GATE_HARD_PFDR) - or, when only FPL's integer FDR exists, FDR >= red_fdr."""
        thr = self.p.hard_pfdr if "pfdr_g1" in self.df.columns else self.p.red_fdr
        return self.fdr(i) >= thr

    def easy_fixture(self, i) -> bool:
        thr = self.p.easy_pfdr if "pfdr_g1" in self.df.columns else self.p.green_fdr
        return self.fdr(i) <= thr

    def dip(self, i):
        """(is_dipping, this_week_xp, avg_next_two) - his xP this week vs the next two (a hard run is ending)."""
        if self.H < 2:
            return False, self.raw[0][i], self.raw[0][i]
        nxt = float(sum(self.raw[k][i] for k in range(1, min(3, self.H))) / (min(3, self.H) - 1))
        this = self.raw[0][i]
        return (nxt >= self.p.dip_min_xp and this < self.p.dip_ratio * nxt), this, nxt

    def best_week(self, i) -> str:
        """When is his fixture run best? -> 'GW12' (the first of the next gameweeks where he projects the most)."""
        k = max(range(min(3, self.H)), key=lambda j: (round(self.raw[j][i], 6), -j))
        return self.gw_label(k)

    def name(self, i) -> str:
        return str(self.df.at[i, "web_name"]) if "web_name" in self.df.columns else str(i)

    def opp(self, i) -> str:
        return str(self.df.at[i, "next_opponent"]) if "next_opponent" in self.df.columns else "?"

    def gw_label(self, k) -> str:
        return f"GW{self.next_gw + k}" if self.next_gw else f"GW+{k}"

    # ---- vetoes ------------------------------------------------------------------------------------------
    def pair_veto(self, o, i):
        """Returns a reason string if the pair must not be executed now, else None."""
        p = self.p
        # sell veto: immediate easy fixture for the man we'd sell
        if self.nfix(o) >= 1 and self.easy_fixture(o) and not self.unavailable(o):
            rank = int(self.df["xp_g1"].rank(ascending=False, method="min").at[i])
            premium = rank <= p.cap_rank and self.raw[0][i] >= p.cap_floor
            if not premium:
                return (f"don't sell {self.name(o)}: green fixture {self.opp(o)} (difficulty {self.fdr(o):.1f}/5 for his position) "
                        f"next gameweek, he's fit and {self.name(i)} isn't a premium captaincy option")
        # WAIT-A-WEEK: the target has no fixture / a hard one / an xP dip right now
        blank = self.nfix(i) == 0
        hard = self.nfix(i) >= 1 and self.hard_fixture(i)
        dipping, this, nxt = self.dip(i)
        dip = self.nfix(i) >= 1 and dipping
        if blank or hard or dip:
            if self.unavailable(o):
                return None                                   # the man he replaces can't play: we need a body now
            gw1_loss = self.raw[0][i] < self.raw[0][o] - p.gw1_tolerance
            if gw1_loss or not p.buy_veto_needs_gw1_loss:
                if blank:
                    why = "has no fixture"
                elif hard:
                    why = f"faces {self.opp(i)}, a hard fixture for his position (difficulty {self.fdr(i):.1f}/5)"
                else:
                    why = f"dips to {this:.1f} xP this week against {nxt:.1f} over the next two"
                return (f"wait a week for {self.name(i)}: he {why} and projects {self.raw[0][i]:.1f} xP vs "
                        f"{self.raw[0][o]:.1f} for {self.name(o)} now. Buy him for {self.best_week(i)} instead "
                        f"(the free transfer is banked, not lost)")
        return None

    # ---- flexibility value -------------------------------------------------------------------------------
    def schedule(self, squad_ids):
        """Blank / double gameweek detection over the next `lookahead` weeks after this one.
        Returns (multiplier, events)."""
        p = self.p
        xi, _ = best_xi(squad_ids, self.pos, self.xp[0])          # who starts now: the players a blank would hurt
        mult, events = 1.0, []
        for k in range(1, min(p.lookahead, self.H - 1) + 1):
            col = f"nfix_g{k + 1}"
            if col not in self.df.columns:
                continue
            nf = self.df[col]
            blanks = sum(1 for i in xi if int(nf.at[i]) == 0 and not self.unavailable(i))
            doubles = sum(1 for i in xi if int(nf.at[i]) >= 2)
            teams_dgw = int(self.df.loc[nf >= 2, "team"].nunique())
            teams_bgw = int(self.df.loc[nf == 0, "team"].nunique())
            decay = math.exp(-p.schedule_decay * (k - 1))
            if blanks:
                inten = min(1.0, blanks / p.bgw_ref)
                mult += p.bgw_amp * inten * decay
                events.append(dict(kind="BGW", k=k, gw=self.gw_label(k), intensity=inten, squad_affected=blanks,
                                   teams=teams_bgw, text=f"{blanks} of your starters {'has' if blanks == 1 else 'have'} no fixture in {self.gw_label(k)}"))
            if teams_dgw >= 2:
                inten = min(1.0, teams_dgw / p.dgw_team_ref) * (1 - doubles / 11)
                if inten > 0.05:
                    mult += p.dgw_amp * inten * decay
                    events.append(dict(kind="DGW", k=k, gw=self.gw_label(k), intensity=inten, squad_affected=doubles,
                                       teams=teams_dgw,
                                       text=f"{teams_dgw} clubs double in {self.gw_label(k)} and only {doubles} of your starters do"))
        return min(mult, p.mult_cap), events

    def flex_generic(self, n_ft: int, mult: float) -> float:
        """F(n): value of entering next week with n free transfers."""
        if n_ft < 2:
            return 0.0
        p = self.p
        u = (mult - 1.0) / (p.mult_cap - 1.0) if p.mult_cap > 1 else 0.0
        g = p.flex_gamma + (0.95 - p.flex_gamma) * max(0.0, min(1.0, u))
        return p.flex_base * mult * sum(g ** j for j in range(n_ft - 1))


# =============================================================================================================
# Public API
# =============================================================================================================
def evaluate_transfer_decision(current_squad, proposed_squad, available_ft, *, players, bank=None, selling=None,
                               next_gw=None, chip=None, params: GateParams | None = None) -> Decision:
    """Decide whether to Execute the proposed transfers (all, or only some of them) or Roll the free transfer(s).

    current_squad / proposed_squad : a Squad, a Plan, or any iterable of 15 player ids.
    available_ft                   : free transfers available for this deadline.
    players                        : model table indexed by player id (xp_g1.., position, team, now_cost, status, ...).
    bank, selling                  : money in the bank and {id: selling price}; read from `current_squad` if it has them.
                                     If the bank is unknown the proposal's own cost is used as the budget.
    chip                           : 'WC'/'FH' bypass the gate (no hits, unlimited transfers); 'TC'/'BB' are valued.
    """
    p = params or GateParams()
    cur_ids, prop_ids = _ids_of(current_squad), _ids_of(proposed_squad)
    if len(cur_ids) != C.SQUAD_SIZE or len(prop_ids) != C.SQUAD_SIZE:
        raise ValueError("Both squads must have 15 players")
    bank = getattr(current_squad, "bank", None) if bank is None else bank
    selling = getattr(current_squad, "selling", None) if selling is None else selling
    f = max(0, int(available_ft))
    outs = [i for i in cur_ids if i not in set(prop_ids)]
    ins = [i for i in prop_ids if i not in set(cur_ids)]
    eng = _Engine(players, cur_ids, prop_ids, f, bank, selling, chip, next_gw, p)
    pairs = pair_transfers(players, outs, ins, bank=None if eng.budget10 is None else (eng.budget10 - sum(eng.sell10.values())) / 10.0,
                           selling=selling)
    cur_per, cur_total = eng.value(cur_ids)
    prop_per, prop_total = eng.value(prop_ids)
    gws = [eng.gw_label(k) for k in range(eng.H)]
    roll_ft = min(p.max_ft, f + 1)

    def base(**kw):
        d = Decision(free_transfers=f, ft_next=roll_ft, current_xp=cur_total, proposed_xp=prop_total,
                     per_gw=[dict(gw=gws[k], current=cur_per[k], proposed=prop_per[k], chosen=cur_per[k])
                             for k in range(eng.H)], **kw)
        return d

    # ---- trivial cases ---------------------------------------------------------------------------------
    if chip in ("WC", "FH"):
        d = base(action="Execute", execute=True, transfers=list(pairs), deferred=[], ids=list(prop_ids),
                 summary="EXECUTE — a Wildcard / Free Hit has no hits and no free-transfer budget to protect.",
                 reason="**EXECUTE** — the gatekeeper is bypassed for Wildcard / Free Hit: transfers are unlimited and "
                        "cost no points, so there is nothing to ration.")
        d.ft_next = f
        d.flags["bypassed"] = True
        return d
    if not pairs:
        extra = (f"You'll enter next week with **{roll_ft} free transfer(s)**." if roll_ft > f else
                 "Your free-transfer bank is already full, so one is wasted — consider a small upgrade if you see one.")
        return base(action="Roll", execute=False, transfers=[], deferred=[], ids=list(cur_ids),
                    summary="ROLL — no transfers proposed.",
                    reason=f"**ROLL** — the optimiser found no worthwhile transfer; your squad is already the best "
                           f"available over the next {eng.H} gameweeks. {extra}")

    # ---- candidate subsets of the proposed transfers ---------------------------------------------------------
    notes = []
    if len(pairs) > p.max_pairs:                         # keep the pairs with the biggest standalone effect
        def solo(pr):
            ids = [i for i in cur_ids if i != pr[0]] + [pr[1]]
            return eng.value(ids)[1]
        pairs = sorted(pairs, key=solo, reverse=True)[:p.max_pairs]
        notes.append(f"Only the {p.max_pairs} most valuable of the proposed transfers were analysed.")
    n = len(pairs)
    pair_veto = [eng.pair_veto(o, i) for o, i in pairs]
    opts: dict[int, _Opt] = {}
    for mask in range(1 << n):
        sel = [pairs[j] for j in range(n) if mask >> j & 1]
        out_set = {o for o, _ in sel}
        ids = [i for i in cur_ids if i not in out_set] + [i for _, i in sel]
        per, tot = eng.value(ids)
        m = len(sel)
        opts[mask] = _Opt(mask=mask, pairs=sel, ids=ids, per_gw=per, total=tot, feasible=eng.feasible(ids),
                          vetoes=[pair_veto[j] for j in range(n) if mask >> j & 1 and pair_veto[j]], m=m,
                          hits=p.hit_cost * max(0, m - f), ft_next=min(p.max_ft, max(f - m, 0) + 1))
    opts[0].feasible = True
    v0 = opts[0].total

    # ideal plan: the feasible subset with the best horizon value if free transfers were unlimited (vetoes ignored)
    ideal = max((o for o in opts.values() if o.feasible), key=lambda o: (round(o.total, 9), -o.m))
    ideal_mask = ideal.mask

    mult, events = eng.schedule(cur_ids)

    def flex(o: _Opt):
        gen = eng.flex_generic(o.ft_next, mult)
        rest = ideal_mask & ~o.mask
        cont = 0.0
        if rest:
            u = opts.get(o.mask | ideal_mask)
            if u is not None and u.feasible:
                gross = sum(eng.w[k] * (u.per_gw[k] - o.per_gw[k]) for k in range(1, eng.H))
                r = _popcount(rest)
                cont = max(0.0, gross - p.hit_cost * max(0, r - o.ft_next) - p.defer_risk * r)
        return max(gen, p.realisation * cont), gen, cont

    # a paid-for transfer must also clear `hit_risk` xP on top of its 4-point hit (forecast noise)
    score = {m_: o.total - o.hits - p.hit_risk * max(0, o.m - f) + flex(o)[0] for m_, o in opts.items()}
    s_roll = score[0]
    flex_roll, gen_roll, cont_roll = flex(opts[0])

    def threshold(o: _Opt) -> float:
        base_thr = p.min_gain if roll_ft > o.ft_next else p.noise_floor
        return base_thr

    # ---- screen candidates ---------------------------------------------------------------------------------
    status, eligible = {}, []
    for mask, o in opts.items():
        if mask == 0:
            continue
        net = o.total - o.hits - v0
        if not o.feasible:
            status[mask] = "not a legal squad (budget / club limit)"
        elif o.vetoes:
            status[mask] = "vetoed: " + o.vetoes[0]
        elif net < threshold(o):
            status[mask] = f"net gain {net:+.1f} is below the {threshold(o):.1f} xP threshold"
        elif score[mask] <= s_roll + 1e-9:
            status[mask] = "rolling scores higher once flexibility is counted"
        else:
            status[mask] = "eligible"
            eligible.append(mask)

    if eligible:
        best = max(eligible, key=lambda m_: (round(score[m_], 9), -opts[m_].m))
        chosen = opts[best]
    else:
        best, chosen = 0, opts[0]
    execute = best != 0
    status[best] = "chosen"

    # ---- explanation -------------------------------------------------------------------------------------------
    def nm(pairs_):
        return ", ".join(f"{eng.name(o)} → {eng.name(i)}" for o, i in pairs_)

    net_chosen = chosen.total - chosen.hits - v0
    deferred = [pr for pr in pairs if pr not in chosen.pairs]
    execd = chosen.pairs
    paid = max(0, chosen.m - f)
    ex_opts = [o for o in opts.values() if o.mask and o.feasible and not o.vetoes]
    best_exec = max(ex_opts, key=lambda o: o.total - o.hits - v0) if ex_opts else None
    best_exec_net = (best_exec.total - best_exec.hits - v0) if best_exec else None

    vet = [(pairs[j], pair_veto[j]) for j in range(n) if pair_veto[j]]
    non_vetoed = [j for j in range(n) if not pair_veto[j]]
    lines = []
    if execute:
        head = (f"**EXECUTE** {'all ' if chosen.m == len(pairs) else ''}{chosen.m} of {len(pairs)} proposed transfer(s) now: "
                f"{nm(execd)}.")
        lines.append(f"Net gain **{net_chosen:+.1f} xP** over the next {eng.H} gameweeks"
                     + (f" after a **−{chosen.hits} pt hit**" if chosen.hits else " with **no hit**")
                     + f" (squad xP {v0:.1f} → {chosen.total:.1f}).")
        gap = score[best] - s_roll
        lines.append(f"That beats rolling by **{gap:+.1f} xP** even after crediting rolling with "
                     f"{flex_roll:.1f} xP of flexibility (you'd have {roll_ft} free transfer(s) next week).")
        if roll_ft == chosen.ft_next:
            lines.append("Your free-transfer bank is full, so waiting would not have kept anything.")
        if paid:
            lines.append(f"Taking {paid} extra transfer(s) costs {paid * p.hit_cost} points, but the gain clears them "
                         f"by more than the {p.hit_risk * paid:.1f} xP safety margin.")
        waits = [r for pr_, r in vet if pr_ in deferred]
        if waits:
            lines.append("**Waiting a week on purpose:** " + " ".join(f"{r}." for r in waits))
        if deferred:
            parts = []
            for pr in deferred:
                add = opts[chosen.mask | (1 << pairs.index(pr))]
                delta = (add.total - add.hits) - (chosen.total - chosen.hits)
                parts.append(f"{eng.name(pr[0])} → {eng.name(pr[1])} ({delta:+.1f} xP if added now"
                             + (f", incl. a {add.hits - chosen.hits}-pt hit" if add.hits > chosen.hits else "") + ")")
            cont_c = flex(chosen)[2]
            lines.append(f"**Held back:** {'; '.join(parts)}. With {chosen.ft_next} free transfer(s) next week you can revisit "
                         f"{'it' if len(deferred) == 1 else 'them'}"
                         + (f" (worth about {cont_c:+.1f} xP then)." if cont_c > 0.05 else "."))
    else:
        head = f"**ROLL** — keep your squad and bank the free transfer (you'll have **{roll_ft}** next week)." \
            if roll_ft > f else "**ROLL** — keep your squad this week (your free-transfer bank is already full)."
        if vet and not non_vetoed:
            lines.append("Every proposed move is better made a week later (fixture timing):")
            lines += [f"- {r}." for _, r in vet]
        elif best_exec_net is not None and best_exec_net < p.min_gain:
            lines.append(f"The best move available now ({nm(best_exec.pairs)}) adds only **{best_exec_net:+.1f} xP** over "
                         f"{eng.H} gameweeks — below the **{p.min_gain:.1f} xP** bar. Your squad is **good enough**.")
        elif best_exec is not None:
            top = max((o for o in opts.values() if o.mask and o.feasible and not o.vetoes),
                      key=lambda o: score[o.mask])
            lines.append(f"Moving now ({nm(top.pairs)}: {top.total - top.hits - v0:+.1f} xP net"
                         + (f", −{top.hits} hit" if top.hits else "") + f") scores {score[top.mask] - s_roll:+.1f} xP versus "
                         f"rolling once the value of flexibility is counted, so rolling is better.")
        if vet and non_vetoed:
            lines.append("Fixture timing: " + " ".join(f"{r}." for _, r in vet))
        ideal_net = ideal.total - v0
        if cont_roll > 0.05 and ideal_net > 0:
            r = ideal.m
            hit_next = p.hit_cost * max(0, r - roll_ft)
            lines.append(f"**Next week** with {roll_ft} free transfer(s) the full plan ({nm(ideal.pairs)}) is worth about "
                         f"**{cont_roll:+.1f} xP** from {eng.gw_label(1)} onwards"
                         + (" with no hit." if not hit_next else f" after a {hit_next}-pt hit."))
    # structural shift
    solo_gain = {}
    for j, pr in enumerate(pairs):
        o = opts[1 << j]
        solo_gain[j] = (o.total - v0) if o.feasible else None
    ideal_pairs_idx = [j for j in range(n) if ideal_mask >> j & 1]
    shift = [j for j in ideal_pairs_idx if len(ideal_pairs_idx) >= 2 and (solo_gain[j] is None or solo_gain[j] < -0.3)]
    if shift and ideal.total - v0 > 0:
        j = shift[0]
        pr = pairs[j]
        alone = "can't be afforded on its own" if solo_gain[j] is None else f"costs {solo_gain[j]:+.1f} xP on its own"
        lines.append(f"**Structural shift:** {eng.name(pr[0])} → {eng.name(pr[1])} {alone} but funds the rest of the plan "
                     f"(together {ideal.total - v0:+.1f} xP). Combos like this need {ideal.m} free transfers to avoid hits"
                     + (f" — rolling gives you {roll_ft}." if roll_ft >= ideal.m else "."))
    if events:
        ev_txt = "; ".join(f"{e['kind']} {e['gw']}: {e['text']}" for e in events[:3])
        lines.append(f"**Schedule:** {ev_txt}. Banked transfers are worth ×{mult:.1f} as much "
                     f"({flex_roll:.1f} xP for rolling), so the engine is hoarding."
                     if not execute else
                     f"**Schedule:** {ev_txt}. Banked transfers are worth ×{mult:.1f} as much, which raised the bar for moving now.")
    lines += [f"_{x}_" for x in notes]

    # per-gw table
    per_gw = [dict(gw=gws[k], current=cur_per[k], proposed=prop_per[k], chosen=chosen.per_gw[k]) for k in range(eng.H)]

    # option table: roll + the best option for each number of transfers + anything vetoed
    rows = [Option("Roll (keep squad)", [], 0, v0, 0.0, flex_roll, s_roll - s_roll,
                   "chosen" if not execute else "baseline")]
    seen = {}
    for mask, o in sorted(opts.items(), key=lambda kv: -score[kv[0]]):
        if not mask:
            continue
        key = (o.m, status[mask].startswith("vetoed"))
        if key in seen:
            continue
        seen[key] = True
        rows.append(Option(f"{o.m} transfer(s): {nm(o.pairs)}", [tuple(x) for x in o.pairs], o.hits, o.total,
                           o.total - o.hits - v0, flex(o)[0], score[mask] - s_roll, status[mask], o.feasible))
    rows.sort(key=lambda r: (not r.feasible, -r.score))

    summary = (f"EXECUTE — {chosen.m} transfer(s): {nm(execd)}" + (f" (−{chosen.hits} pts)" if chosen.hits else "")
               if execute else
               ("ROLL — " + ("better to wait a week for the fixtures" if vet and not non_vetoed else
                             f"best move adds only {best_exec_net:+.1f} xP" if best_exec_net is not None and best_exec_net < p.min_gain
                             else "flexibility beats moving now")))
    d = Decision(action="Execute" if execute else "Roll", execute=execute, summary=summary,
                 reason=f"{head}\n\n" + "\n\n".join(f"- {x}" if not x.startswith("- ") else x for x in lines),
                 transfers=[tuple(x) for x in execd], deferred=[tuple(x) for x in deferred],
                 ids=list(chosen.ids), hits=chosen.hits, free_transfers=f,
                 ft_next=chosen.ft_next, net_gain=net_chosen if execute else 0.0,
                 best_alternative_net=None if execute else best_exec_net,
                 flex_value=flex(chosen)[0], flex_multiplier=mult, score_roll=s_roll, score_chosen=score[best],
                 current_xp=v0, proposed_xp=prop_total, per_gw=per_gw, options=rows,
                 vetoes=[dict(out=o, inn=i, reason=r, kind="sell" if r.startswith("don't sell") else "buy")
                         for (o, i), r in zip(pairs, pair_veto) if r],
                 events=events, flags=dict(structural_shift=bool(shift), pairs=pairs, ideal=[tuple(x) for x in ideal.pairs],
                                           threshold=threshold(chosen) if execute else p.min_gain))
    return d
