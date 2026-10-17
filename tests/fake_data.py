"""Synthetic FPL world with the same JSON shapes as the real API.

Used to test the model and the app without internet. Hidden "true" parameters generate results, so we can
check the model's xP against the real expected points (by Monte-Carlo) rather than just eyeballing it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TEAM_NAMES = ["Arsenal", "Aston Villa", "Bournemouth", "Brentford", "Brighton", "Chelsea", "Crystal Palace",
              "Everton", "Fulham", "Leeds", "Liverpool", "Man City", "Man Utd", "Newcastle", "Nott'm Forest",
              "Spurs", "West Ham", "Wolves", "Burnley", "Sunderland"]
SHORT = ["ARS", "AVL", "BOU", "BRE", "BHA", "CHE", "CRY", "EVE", "FUL", "LEE", "LIV", "MCI", "MUN", "NEW", "NFO",
         "TOT", "WHU", "WOL", "BUR", "SUN"]
POS_COUNTS = {1: 3, 2: 8, 3: 9, 4: 6}
GOAL_PTS = {1: 6, 2: 6, 3: 5, 4: 4}
CS_PTS = {1: 4, 2: 4, 3: 1, 4: 0}
DC_THR = {1: 999, 2: 10, 3: 12, 4: 12}
MU_H, MU_A = 1.55, 1.25


class World:
    def __init__(self, seed=7, next_gw=8, dgw=True, dgw_gw=None):
        self.rng = np.random.default_rng(seed)
        r = self.rng
        self.next_gw = next_gw
        self.dgw_gw = dgw_gw
        self.teams = np.arange(1, 21)
        self.att = np.exp(r.normal(0, 0.22, 20))
        self.de = np.exp(r.normal(0, 0.20, 20))
        self.fixtures = self._make_fixtures(dgw)
        self.players = self._make_players()
        self.live = {}
        self.fx_results = {}
        for g in range(1, next_gw):
            self._play_gw(g)

    # ---- fixtures ----------------------------------------------------------------------------------
    def _make_fixtures(self, dgw):
        t = list(range(20))
        rounds = []
        for rd in range(19):
            pairs = [(t[i], t[19 - i]) for i in range(10)]
            rounds.append(pairs)
            t = [t[0]] + [t[-1]] + t[1:-1]
        fx, fid = [], 1
        for leg in range(2):
            for rd, pairs in enumerate(rounds):
                gw = rd + 1 + 19 * leg
                for a, b in pairs:
                    h, aw = (a, b) if (rd + leg) % 2 == 0 else (b, a)
                    fx.append(dict(id=fid, event=gw, team_h=h + 1, team_a=aw + 1)); fid += 1
        if dgw:     # a double gameweek for 4 teams and a blank for 2 in GW(next+1)
            g = self.dgw_gw or self.next_gw + 1
            fx = [f for f in fx if not (f["event"] == g and (f["team_h"] in (3, 4) or f["team_a"] in (3, 4)))]
            fx.append(dict(id=fid, event=g, team_h=1, team_a=5)); fid += 1
            fx.append(dict(id=fid, event=g, team_h=6, team_a=2)); fid += 1
        return fx

    # ---- players -----------------------------------------------------------------------------------
    def _make_players(self):
        r = self.rng
        rows, pid = [], 1
        for team in self.teams:
            for et, cnt in POS_COUNTS.items():
                q = np.sort(np.exp(r.normal(0, 0.55, cnt)))[::-1]
                starters = {1: 1, 2: 4, 3: 4, 4: 2}[et]
                for j in range(cnt):
                    start_p = 0.93 if j < starters else (0.30 if j < starters + 2 else 0.04)
                    if et == 1 and j > 0:
                        start_p = 0.02
                    quality = q[j]
                    base_cost = {1: 4.0, 2: 4.0, 3: 4.5, 4: 4.5}[et]
                    raw = (base_cost + (quality ** 1.6) * {1: 0.8, 2: 1.2, 3: 3.2, 4: 3.6}[et]
                           + (0.3 if start_p > 0.5 else 0))
                    cost = round(round(min(raw, {1: 5.5, 2: 7.0, 3: 13.0, 4: 14.5}[et]) * 2) / 2, 1)
                    rows.append(dict(
                        id=pid, team=int(team), element_type=et, quality=quality, start_p=start_p,
                        sub_p=0.45 if 0.1 < start_p < 0.5 else (0.15 if start_p > 0.5 else 0.03),
                        p60=0.82, cost=cost,
                        xg90=float({1: 0.0, 2: 0.04, 3: 0.14, 4: 0.40}[et] * quality ** 1.2),
                        xa90=float({1: 0.01, 2: 0.07, 3: 0.14, 4: 0.12}[et] * quality ** 1.1),
                        bonus90=float({1: 0.16, 2: 0.16, 3: 0.2, 4: 0.22}[et] * quality ** 0.6),
                        sv90=3.2 if et == 1 else 0.0,
                        dc=float({1: 0.0, 2: 0.30, 3: 0.10, 4: 0.04}[et]),
                        yc90={1: 0.04, 2: 0.15, 3: 0.12, 4: 0.10}[et]))
                    pid += 1
        return pd.DataFrame(rows)

    # ---- simulation ---------------------------------------------------------------------------------
    def _team_lambda(self, h, a):
        return MU_H * self.att[h - 1] * self.de[a - 1], MU_A * self.att[a - 1] * self.de[h - 1]

    def simulate(self, gw, rng, results=None):
        """Simulate gameweek `gw` for every player. Returns stats dict of arrays. Also fixture results."""
        P = self.players
        n = len(P)
        team = P["team"].to_numpy()
        et = P["element_type"].to_numpy()
        fx = [f for f in self.fixtures if f["event"] == gw]
        acc = {k: np.zeros(n) for k in ["minutes", "starts", "goals_scored", "assists", "clean_sheets", "goals_conceded",
                                         "yellow_cards", "red_cards", "saves", "bonus", "expected_goals",
                                         "expected_assists", "expected_goals_conceded", "total_points",
                                         "defensive_contribution", "own_goals", "penalties_saved", "penalties_missed"]}
        res = []
        for f in fx:
            lh, la = self._team_lambda(f["team_h"], f["team_a"])
            gh, ga = rng.poisson(lh), rng.poisson(la)
            res.append((f, gh, ga))
            for side, tid, lam_own, lam_opp, g_own, g_opp in (("h", f["team_h"], lh, la, gh, ga),
                                                                ("a", f["team_a"], la, lh, ga, gh)):
                m = np.where(team == tid)[0]
                p = P.iloc[m]
                start = rng.random(len(m)) < p["start_p"].to_numpy()
                sub = (~start) & (rng.random(len(m)) < p["sub_p"].to_numpy())
                full = rng.random(len(m)) < 0.72
                mins = np.where(start, np.where(full | (rng.random(len(m)) < 0.4), 90, rng.integers(45, 89, len(m))), 0)
                mins = np.where(sub, rng.integers(8, 40, len(m)), mins).astype(float)
                # attacking output scales with the opponent's leakiness and venue only (a team's own strength is
                # already inside a player's rate)
                opp_de = self.de[(f["team_a"] if side == "h" else f["team_h"]) - 1]
                venue = (MU_H if side == "h" else MU_A) / ((MU_H + MU_A) / 2)
                mult = opp_de * venue
                xg = p["xg90"].to_numpy() * mins / 90 * mult
                xa = p["xa90"].to_numpy() * mins / 90 * mult
                goals = rng.poisson(xg)
                assists = rng.poisson(xa)
                conceded = rng.binomial(g_opp, np.clip(mins / 90, 0, 1))
                cs = ((mins >= 60) & (conceded == 0)).astype(float)
                shots = (lam_opp / ((MU_H + MU_A) / 2))
                saves = rng.poisson(p["sv90"].to_numpy() * mins / 90 * shots)
                bmean = p["bonus90"].to_numpy() * mins / 90
                bonus = rng.binomial(3, np.clip(bmean / 3 * 1.0, 0, 1))
                dc_hit = (mins >= 60) & (rng.random(len(m)) < p["dc"].to_numpy())
                thr = np.array([DC_THR[e] for e in p["element_type"]])
                dc_val = np.where(dc_hit, thr + rng.integers(0, 4, len(m)), np.maximum(0, thr - rng.integers(1, 8, len(m))))
                yc = (rng.random(len(m)) < p["yc90"].to_numpy() * mins / 90).astype(float)
                gp = np.array([GOAL_PTS[e] for e in p["element_type"]])
                cp = np.array([CS_PTS[e] for e in p["element_type"]])
                defender = np.isin(p["element_type"].to_numpy(), (1, 2))
                pts = ((mins > 0) * 1 + (mins >= 60) * 1 + goals * gp + assists * 3 + cs * cp
                       - defender * (conceded // 2) + (p["element_type"].to_numpy() == 1) * (saves // 3)
                       + bonus + dc_hit * 2 - yc)
                for key, val in (("minutes", mins), ("starts", start.astype(float)), ("goals_scored", goals),
                                 ("assists", assists), ("clean_sheets", cs), ("goals_conceded", conceded),
                                 ("yellow_cards", yc), ("saves", saves), ("bonus", bonus),
                                 ("expected_goals", xg), ("expected_assists", xa),
                                 ("expected_goals_conceded", lam_opp * np.clip(mins / 90, 0, 1)),
                                 ("total_points", pts), ("defensive_contribution", dc_val)):
                    acc[key][m] += val
        if results is not None:
            results.extend(res)
        return acc

    def _play_gw(self, gw):
        res = []
        acc = self.simulate(gw, self.rng, res)
        self.fx_results[gw] = res
        df = pd.DataFrame(acc)
        df.insert(0, "gw", gw)
        df.insert(0, "id", self.players["id"].to_numpy())
        df["has_dc"] = True
        self.live[gw] = df

    def truth_xp(self, gw, n_sims=400, seed=99):
        rng = np.random.default_rng(seed)
        tot = np.zeros(len(self.players))
        for _ in range(n_sims):
            tot += self.simulate(gw, rng)["total_points"]
        return pd.Series(tot / n_sims, index=self.players["id"].to_numpy())

    # ---- API-shaped payloads ----------------------------------------------------------------------
    def bootstrap(self):
        P = self.players
        season = pd.concat(list(self.live.values())).groupby("id").sum(numeric_only=True)
        elements = []
        for r in P.itertuples():
            s = season.loc[r.id]
            status, news, chance = "a", "", None
            if r.id % 53 == 0:
                status, news, chance = "i", "Knee injury - Expected back 20 Nov", 0
            elif r.id % 41 == 0:
                status, news, chance = "d", "Hamstring - 50% chance of playing", 50
            elif r.id % 97 == 0:
                status, news, chance = "s", "Suspended until 25 Oct", 0
            elements.append(dict(
                id=int(r.id), code=100000 + int(r.id), team=int(r.team), team_code=int(r.team) + 2,
                element_type=int(r.element_type), first_name=f"First{r.id}", second_name=f"Last{r.id}",
                web_name=f"Last{r.id}", now_cost=int(round(r.cost * 10)), cost_change_start=int(r.id % 3) - 1,
                status=status, news=news, chance_of_playing_next_round=chance, chance_of_playing_this_round=chance,
                minutes=int(s["minutes"]), total_points=int(s["total_points"]), bonus=int(s["bonus"]),
                goals_scored=int(s["goals_scored"]), assists=int(s["assists"]),
                expected_goals=f"{s['expected_goals']:.2f}", expected_assists=f"{s['expected_assists']:.2f}",
                expected_goals_conceded=f"{s['expected_goals_conceded']:.2f}",
                selected_by_percent=f"{min(60, r.quality * 8):.1f}", form=f"{s['total_points'] / max(1, self.next_gw - 1):.1f}",
                ep_next=f"{max(0.5, s['total_points'] / max(1, self.next_gw - 1) * 0.9):.1f}", ep_this="0",
                transfers_in_event=int((r.id * 7919) % 400) * 1500, transfers_out_event=int((r.id * 104729) % 300) * 1500,
                penalties_order=1 if (r.element_type == 4 and r.start_p > 0.9 and r.quality > 1.2) else None,
                corners_and_indirect_freekicks_order=1 if (r.element_type == 3 and r.start_p > 0.9 and r.id % 4 == 0) else None,
                direct_freekicks_order=None))
        teams = []
        att_s = (1100 + 300 * np.log(self.att)).round()
        de_s = (1100 - 300 * np.log(self.de)).round()
        for i, t in enumerate(self.teams):
            teams.append(dict(id=int(t), code=int(t) + 2, name=TEAM_NAMES[i], short_name=SHORT[i],
                              strength_attack_home=int(att_s[i] + 20), strength_attack_away=int(att_s[i] - 20),
                              strength_defence_home=int(de_s[i] + 20), strength_defence_away=int(de_s[i] - 20)))
        events = []
        for g in range(1, 39):
            events.append(dict(id=g, name=f"Gameweek {g}", deadline_time=f"2026-{8 + (g * 7 + 21) // 30 if g < 12 else 12:02d}-"
                               f"{(g * 7) % 27 + 1:02d}T17:30:00Z",
                               finished=g < self.next_gw, is_next=g == self.next_gw, is_current=g == self.next_gw - 1))
        # make deadlines strictly increasing
        base = pd.Timestamp("2026-08-21T17:30:00Z")
        for g, e in enumerate(events):
            e["deadline_time"] = (base + pd.Timedelta(days=7 * g)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return dict(elements=elements, teams=teams, events=events,
                    element_types=[dict(id=i, singular_name_short=s) for i, s in zip((1, 2, 3, 4), ("GKP", "DEF", "MID", "FWD"))])

    def fixtures_json(self):
        out = []
        for f in self.fixtures:
            row = dict(f)
            done = f["event"] < self.next_gw
            row["finished"] = done
            row["team_h_difficulty"] = int(np.clip(round(2 + 2 * self.att[f["team_a"] - 1] * self.de[f["team_h"] - 1]), 1, 5))
            row["team_a_difficulty"] = int(np.clip(round(2 + 2 * self.att[f["team_h"] - 1] * self.de[f["team_a"] - 1]), 1, 5))
            row["team_h_score"] = row["team_a_score"] = None
            if done:
                for ff, gh, ga in self.fx_results[f["event"]]:
                    if ff["id"] == f["id"]:
                        row["team_h_score"], row["team_a_score"] = int(gh), int(ga)
            out.append(row)
        return out

    def live_raw(self, gw):
        d = self.live[gw]
        els = []
        for r in d.itertuples():
            stats = {c: float(getattr(r, c)) for c in d.columns if c not in ("id", "gw", "has_dc")}
            stats["starts"] = float(r.starts)
            els.append(dict(id=int(r.id), stats=stats, explain=[]))
        return dict(elements=els)

    def user_team(self, seed=3):
        """A legal 15-man squad (2/5/5/3, max 3 per club) of mid-priced players, with picks/history/transfers JSON."""
        rng = np.random.default_rng(seed)
        P = self.players.copy()
        P = P[P["start_p"] > 0.5]
        chosen, per_team = [], {}
        for et, cnt in ((1, 2), (2, 5), (3, 5), (4, 3)):
            pool = P[P["element_type"] == et].sample(frac=1, random_state=int(rng.integers(1e6)))
            k = 0
            for r in pool.itertuples():
                if per_team.get(r.team, 0) >= 3 or r.id in chosen:
                    continue
                chosen.append(int(r.id)); per_team[r.team] = per_team.get(r.team, 0) + 1; k += 1
                if k == cnt:
                    break
        pos_of = dict(zip(P["id"], P["element_type"])); pos_of.update(dict(zip(self.players["id"], self.players["element_type"])))
        gk = [i for i in chosen if pos_of[i] == 1]; de = [i for i in chosen if pos_of[i] == 2]
        mi = [i for i in chosen if pos_of[i] == 3]; fw = [i for i in chosen if pos_of[i] == 4]
        order = [gk[0]] + de[:4] + mi[:4] + fw[:2] + [gk[1]] + [de[4], mi[4], fw[2]]
        picks = [dict(element=int(e), position=k + 1, is_captain=(k == 9), is_vice_captain=(k == 10), multiplier=1)
                 for k, e in enumerate(order)]
        cost = dict(zip(self.players["id"], self.players["cost"]))
        bank = 5
        value = int(sum(cost[e] * 10 for e in order))
        g = self.next_gw - 1
        hist = dict(current=[dict(event=i, event_transfers=0, event_transfers_cost=0, bank=bank, value=value, points=45 + i)
                             for i in range(1, g + 1)], past=[], chips=[dict(name="wildcard", event=2, time="x")])
        pk = dict(active_chip=None, picks=picks, entry_history=dict(event=g, bank=bank, value=value))
        # one transfer made in GW5: bought a player at a lower price than now -> selling price uses half the rise
        return dict(history=hist, picks={g: pk}, transfers=[], squad=order)
