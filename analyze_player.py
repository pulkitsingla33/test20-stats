"""
Ball-by-ball analytics for individual players, from the match pages on test20.gullyball.com.

Add a player to PLAYERS in players.py (role "bowling" or "batting"); every match they played is found
automatically, so new matches are picked up on the next run.

Usage:
  .venv\\Scripts\\python analyze_player.py            # uses cached match data, downloads new matches
  .venv\\Scripts\\python analyze_player.py --refresh  # downloads every match again
Writes player_data/<slug>.json; build_player_page.py turns those into docs/<slug>.html.
"""
import csv
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime

import extract_test20_stats as x
import match_cache

from players import PLAYERS  # noqa: E402  (list of players lives in players.py)

WICKET_TYPES = ("catch", "caught", "bowled", "lbw", "stumped", "hitWicket", "caughtAndBowled")
TEAM_FIX = {"South asia": "South Asia"}


def pct(a, b, nd=1):
    return round(a * 100 / b, nd) if b else 0.0


def econ(runs, balls):
    return round(runs * 6 / balls, 2) if balls else 0.0


def phase(over):
    return "Powerplay (1-6)" if over <= 6 else "Middle (7-15)" if over <= 15 else "Death (16-20)"


def bat_runs(ball):
    """Runs credited to the batter on a legal ball record ('4', 'W', 'W1' ...)."""
    if ball.get("isBye") or ball.get("isLegBye"):
        return 0
    digits = re.sub(r"\D", "", str(ball.get("ballrun", "")))
    return int(digits) if digits else 0


def match_context(m):
    """Lookups shared by both analyses for one match."""
    names, prof = m["names"], m["profiles"]
    nm = lambda u: (prof.get(u, {}).get("name") or names.get(u, u)) if u not in (None, "null", "") else ""
    gender = dict(m.get("genders", {}))
    for i in m["innings"]:
        for b in i["batsManDetail"]:
            if b.get("gender"):
                gender[b["batsmanName"]] = b["gender"]
        for b in i["bowlerDetail"]:
            if b.get("gender"):
                gender[b["bowlerName"]] = b["gender"]
    totals = {i["inningId"]: x.to_int(i["inningRun"]) for i in m["innings"]}
    return nm, gender, totals


def chase_target(inns, inn, totals):
    if inn["inningId"] != "4":
        return None
    bat_team = inn["battingTeam"]
    agg_bat = sum(totals[i["inningId"]] for i in inns if i["battingTeam"] == bat_team and i["inningId"] != "4")
    agg_bowl = sum(totals[i["inningId"]] for i in inns if i["battingTeam"] != bat_team)
    return agg_bowl - agg_bat + 1


def score_before_map(inn):
    """For every ball record in an innings: (score, wickets) before it was bowled."""
    prev, out = (0, 0), {}
    for o in inn.get("overDetail", []):
        for b in o.get("balls", []):
            out[id(b)] = prev
            prev = (x.to_int(b.get("currentScore")), x.to_int(b.get("currentWicket")))
    return out


def bowl_type(skills):
    s = " ".join(skills).lower()
    if not s:
        return None
    return "Spin" if any(k in s for k in ("spin", "off_break", "leg_break", "orthodox", "chinaman")) else "Pace"


def group(rows, key_fn, runs_key):
    g = defaultdict(lambda: {"balls": 0, "runs": 0, "dots": 0, "wkts": 0, "fours": 0, "sixes": 0, "ones": 0})
    for d in rows:
        k = key_fn(d)
        if k is None:
            continue
        s = g[k]
        s["balls"] += 1
        s["runs"] += d[runs_key]
        s["dots"] += int(d[runs_key] == 0)
        s["wkts"] += int(d["wicket"])
        s["fours"] += int(d["runs"] == 4)
        s["sixes"] += int(d["runs"] == 6)
        s["ones"] += int(d["runs"] in (1, 2, 3))
    out = []
    for k, s in g.items():
        s.update(key=k, econ=econ(s["runs"], s["balls"]), sr=pct(s["runs"], s["balls"]),
                 dot_pct=pct(s["dots"], s["balls"]), bnd_pct=pct(s["fours"] + s["sixes"], s["balls"]))
        out.append(s)
    return out


def match_meta(results, mid):
    r = results.get(mid, {})
    dt = datetime.strptime(r["Date"], "%b %d, %Y, %I:%M %p") if r.get("Date") else None
    return {"date": r.get("Date", ""), "sort": dt.isoformat() if dt else mid, "short": dt.strftime("%d %b").lstrip("0") if dt else mid,
            "result": (r.get("Result") or "").rstrip("!")}


# ============================================================ BOWLING
def analyse_bowling(user, raw, results):
    dl, spells = [], []
    for mid, m in raw.items():
        nm, gender, totals = match_context(m)
        inns = m["innings"]
        for inn in inns:
            mine = [(o, b) for o in inn.get("overDetail", []) for b in o.get("balls", []) if b.get("bowler") == user]
            if not mine:
                continue
            target = chase_target(inns, inn, totals)
            sbm = score_before_map(inn)
            others_r = sum(x.to_int(b["bowlerRun"]) for b in inn["bowlerDetail"] if b["bowlerName"] != user)
            others_b = sum(x.to_int(b["bowlerBall"]) for b in inn["bowlerDetail"] if b["bowlerName"] != user)
            card = next(b for b in inn["bowlerDetail"] if b["bowlerName"] == user)
            for o, b in mine:
                over_no, ball_no = x.to_int(o.get("overName")), x.to_int(b.get("ballId"))
                sb, wb = sbm[id(b)]
                runs = bat_runs(b)
                extras_list = b.get("wide_noBall", [])
                extras = sum(x.to_int(e.get("run")) for e in extras_list)
                bye_runs = x.to_int(b.get("ballrun")) if (b.get("isBye") or b.get("isLegBye")) else 0
                out_type = b.get("outType") or ""
                sd = b.get("strikerDetails") or {}
                striker = b.get("batsMan")
                dl.append({
                    "match": mid, "inning": inn["inningId"], "over": over_no, "ball": ball_no,
                    "batter": striker, "batter_name": nm(striker), "gender": gender.get(striker, ""),
                    "runs": runs, "extras": extras, "wides": sum(e.get("type") == "Wide" for e in extras_list),
                    "noballs": sum(e.get("type") != "Wide" for e in extras_list),
                    "conceded": runs + extras,  # byes/leg-byes are not charged to the bowler
                    "byes": bye_runs,
                    "wicket": out_type in WICKET_TYPES, "out_type": out_type,
                    "fielder_name": nm(b.get("catchTaken")), "run_out": out_type == "runOut",
                    "batter_balls_before": max(0, x.to_int(sd.get("ballsPlayed")) - 1),
                    "batter_runs_before": max(0, x.to_int(sd.get("runsScored")) - runs),
                    "score_before": sb, "wkts_before": wb, "target": target,
                    "need": (target - sb) if target else None,
                    "balls_left": (120 - ((over_no - 1) * 6 + ball_no - 1)) if target else None,
                    "commentary": b.get("ballCommentary", ""),
                })
            meta = match_meta(results, mid)
            spells.append({
                "match": mid, **meta, "inning": inn["inningId"],
                "batting_team": TEAM_FIX.get(inn["battingTeam"], inn["battingTeam"]), "target": target,
                "overs_list": sorted({x.to_int(o.get("overName")) for o, _ in mine}),
                "figures": {"balls": x.to_int(card["bowlerBall"]), "runs": x.to_int(card["bowlerRun"]),
                            "wkts": x.to_int(card["bowlerWkt"]), "maidens": x.to_int(card["maiden"]),
                            "wides": x.to_int(card["wideBall"]), "noballs": x.to_int(card["noBall"])},
                "others_econ": econ(others_r, others_b) if others_b else None,
                "innings_score": f"{x.to_int(inn['inningRun'])}/{x.to_int(inn['inningWkt'])}",
            })
    spells.sort(key=lambda s: s["sort"])
    order = {s["match"]: i for i, s in enumerate(spells)}
    dl.sort(key=lambda d: (order[d["match"]], d["over"], d["ball"]))
    return dl, spells


def summarise_bowling(user, dl, spells, bowling_csv):
    B, R = len(dl), sum(d["conceded"] for d in dl)
    W = sum(d["wicket"] for d in dl)
    dots = sum(d["conceded"] == 0 for d in dl)
    fours, sixes = sum(d["runs"] == 4 for d in dl), sum(d["runs"] == 6 for d in dl)

    dist = {"Dot": 0, "1": 0, "2": 0, "3": 0, "4": 0, "6": 0, "Wicket": 0, "Wide": 0}
    for d in dl:
        dist["Wide"] += d["wides"]
        if d["wicket"]:
            dist["Wicket"] += 1
        elif d["runs"] in (4, 6):
            dist[str(d["runs"])] += 1
        elif d["runs"] == 0:
            dist["Dot"] += 1
        else:
            dist[str(min(d["runs"], 3))] += 1

    overs, spell_pos = [], {}
    for sp in spells:
        for i, ov in enumerate(sp["overs_list"], 1):
            rows = [d for d in dl if d["match"] == sp["match"] and d["over"] == ov]
            spell_pos[(sp["match"], ov)] = i
            overs.append({"match": sp["match"], "date": sp["date"], "short": sp["short"], "over": ov, "spell_over": i,
                          "runs": sum(d["conceded"] for d in rows), "wkts": sum(d["wicket"] for d in rows),
                          "dots": sum(d["conceded"] == 0 for d in rows),
                          "balls": [("wd " if d["wides"] else "") + ("W" if d["wicket"] else "." if d["runs"] == 0 else str(d["runs"])) for d in rows]})

    after = {"boundary": defaultdict(int), "dot": defaultdict(int)}
    best = 0
    for sp in spells:
        seq = [d for d in dl if d["match"] == sp["match"]]
        cur = 0
        for i, d in enumerate(seq):
            cur = cur + 1 if d["conceded"] == 0 else 0
            best = max(best, cur)
            if i == 0:
                continue
            prev = seq[i - 1]
            o = "W" if d["wicket"] else "Boundary" if d["runs"] in (4, 6) else "Dot" if d["conceded"] == 0 else "Runs"
            if prev["runs"] in (4, 6) and prev["over"] == d["over"]:
                after["boundary"][o] += 1
            if prev["conceded"] == 0 and not prev["wicket"]:
                after["dot"][o] += 1

    wkts = [{k: d[k] for k in ("match", "over", "ball", "batter_name", "out_type", "fielder_name",
                                "batter_runs_before", "batter_balls_before", "score_before", "wkts_before", "commentary")}
            for d in dl if d["wicket"]]
    run_outs = [{k: d[k] for k in ("match", "over", "ball", "batter_name", "fielder_name")} for d in dl if d["run_out"]]
    matchups = sorted(group(dl, lambda d: d["batter_name"], "conceded"), key=lambda r: (-r["balls"], -r["runs"]))

    with open(bowling_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        w, _, p = r["Overs"].partition(".")
        r["_b"] = int(w) * 6 + int(p or 0)
        r["DotPct"] = pct(int(r["Dots"]), r["_b"])
    pool = [r for r in rows if r["_b"] >= 48]

    def rank(key, low_better):
        vals = sorted(pool, key=lambda r: float(r[key]) if r[key] not in ("-", "") else 1e9, reverse=not low_better)
        return [next((i for i, r in enumerate(vals, 1) if r["Username"] == user), None), len(vals)]

    comp = {"pool": len(pool), "econ_rank": rank("Econ", True), "dot_rank": rank("DotPct", False),
            "wkts_rank": rank("Wkts", False),
            "pool_econ": econ(sum(int(r["Runs"]) for r in pool), sum(r["_b"] for r in pool)),
            "pool_dot_pct": pct(sum(int(r["Dots"]) for r in pool), sum(r["_b"] for r in pool)),
            "all_econ": econ(sum(int(r["Runs"]) for r in rows), sum(r["_b"] for r in rows))}

    return {
        "totals": {"balls": B, "overs": x.balls_to_overs(B), "runs": R, "wkts": W, "dots": dots,
                   "econ": econ(R, B), "avg": round(R / W, 2) if W else None, "sr": round(B / W, 1) if W else None,
                   "dot_pct": pct(dots, B), "fours": fours, "sixes": sixes,
                   "balls_per_bnd": round(B / (fours + sixes), 1) if fours + sixes else None,
                   "bnd_run_share": pct(fours * 4 + sixes * 6, R),
                   "wides": sum(d["wides"] for d in dl), "noballs": sum(d["noballs"] for d in dl),
                   "singles": sum(1 for d in dl if d["runs"] == 1 and not d["wicket"]),
                   "longest_dot_streak": best},
        "spells": spells, "overs": overs, "distribution": dist,
        "by_ball": sorted(group(dl, lambda d: d["ball"], "conceded"), key=lambda r: r["key"]),
        "by_phase": group(dl, lambda d: phase(d["over"]), "conceded"),
        "by_state": group(dl, lambda d: "New batter (0-9 balls)" if d["batter_balls_before"] < 10 else "Set batter (10+ balls)", "conceded"),
        "by_spell_over": sorted(group(dl, lambda d: spell_pos[(d["match"], d["over"])], "conceded"), key=lambda r: r["key"]),
        "after": {k: dict(v) for k, v in after.items()},
        "wickets": wkts, "run_outs": run_outs, "matchups": matchups, "comparison": comp, "deliveries": dl,
    }


# ============================================================ BATTING
def analyse_batting(user, raw, results):
    bl, inns_out = [], []
    for mid, m in raw.items():
        nm, gender, totals = match_context(m)
        prof = m["profiles"]
        inns = m["innings"]
        for inn in inns:
            card = next((b for b in inn["batsManDetail"] if b["batsmanName"] == user and x.to_int(b["batOrderId"])), None)
            if not card:
                continue
            target = chase_target(inns, inn, totals)
            sbm = score_before_map(inn)
            faced, runs_so_far, entry, partner_runs = 0, 0, None, 0
            seq = []
            for o in inn.get("overDetail", []):
                over_no = x.to_int(o.get("overName"))
                for b in o.get("balls", []):
                    # no-balls are stored before the legal ball; they count as balls faced
                    events = [(e, True) for e in b.get("wide_noBall", []) if e.get("type") != "Wide"] + [(b, False)]
                    for ev, is_nb in events:
                        involved = user in (ev.get("batsMan"), ev.get("nonStriker"))
                        if involved and entry is None:
                            sb, wb = sbm[id(b)]
                            entry = {"over": over_no, "ball": x.to_int(b.get("ballId")), "score": sb, "wkts": wb}
                        if ev.get("batsMan") != user:
                            if involved and not is_nb:
                                partner_runs += bat_runs(ev)
                            continue
                        r = 0 if is_nb else bat_runs(ev)
                        out_type = "" if is_nb else (ev.get("outType") or "")
                        out_player = ev.get("outPlayerName")
                        dismissed = bool(out_type) and (out_player in (None, "null", "", user))
                        bowler = ev.get("bowler")
                        sb, wb = sbm[id(b)]
                        bt = bowl_type(prof.get(bowler, {}).get("bowl", []))
                        seq.append({
                            "match": mid, "inning": inn["inningId"], "over": over_no, "ball": x.to_int(b.get("ballId")),
                            "noball": is_nb, "runs": r, "wicket": dismissed, "out_type": out_type if dismissed else "",
                            "bowler": bowler, "bowler_name": nm(bowler), "bowler_gender": gender.get(bowler, ""),
                            "bowler_type": bt, "fielder_name": nm(ev.get("catchTaken")) if dismissed else "",
                            "faced_before": faced, "runs_before": runs_so_far,
                            "score_before": sb, "wkts_before": wb, "target": target,
                            "need": (target - sb) if target else None,
                            "commentary": ev.get("ballCommentary", ""),
                        })
                        faced += 1
                        runs_so_far += r
            bl.extend(seq)
            meta = match_meta(results, mid)
            team_total = x.to_int(inn["inningRun"])
            out_ball = next((d for d in seq if d["wicket"]), None)
            inns_out.append({
                "match": mid, **meta, "inning": inn["inningId"],
                "opponent": (lambda t: TEAM_FIX.get(t, t))(next((i["battingTeam"] for i in inns if i["battingTeam"] != inn["battingTeam"]), "")),
                "runs": x.to_int(card["batsmanRun"]), "balls": x.to_int(card["batsmanBall"]),
                "fours": x.to_int(card["batsmanFour"]), "sixes": x.to_int(card["batsmanSix"]),
                "bat_order": x.to_int(card["batOrderId"]),
                "out": card.get("batsmanOutTag") or "", "not_out": not (card.get("batsmanOutTag") or ""),
                "bowler_name": nm(card.get("bowler")), "fielder_name": nm(card.get("catchTaken")),
                "entry": entry, "team_total": f"{team_total}/{x.to_int(inn['inningWkt'])}",
                "share": pct(x.to_int(card["batsmanRun"]), team_total), "partner_runs": partner_runs,
                "target": target, "out_over": f"{out_ball['over']}.{out_ball['ball']}" if out_ball else None,
                "check": {"runs": sum(d["runs"] for d in seq), "balls": len(seq)},
            })
    inns_out.sort(key=lambda s: s["sort"])
    order = {(s["match"], s["inning"]): i for i, s in enumerate(inns_out)}
    bl.sort(key=lambda d: (order[(d["match"], d["inning"])], d["faced_before"]))
    return bl, inns_out


def tournament_batting_pool(raw, min_balls=40):
    """Dot %, boundary % and strike rate for every batter with min_balls+ balls, from ball-by-ball data."""
    agg = defaultdict(lambda: {"balls": 0, "runs": 0, "dots": 0, "bnd": 0})
    for m in raw.values():
        for inn in m["innings"]:
            for o in inn.get("overDetail", []):
                for b in o.get("balls", []):
                    for e in b.get("wide_noBall", []):
                        if e.get("type") != "Wide" and e.get("batsMan"):
                            a = agg[e["batsMan"]]
                            a["balls"] += 1
                            a["dots"] += 1
                    if not b.get("batsMan"):
                        continue
                    a = agg[b["batsMan"]]
                    r = bat_runs(b)
                    a["balls"] += 1
                    a["runs"] += r
                    a["dots"] += int(r == 0)
                    a["bnd"] += int(r in (4, 6))
    pool = {u: v for u, v in agg.items() if v["balls"] >= min_balls}
    for v in pool.values():
        v["sr"], v["dot_pct"], v["bnd_pct"] = pct(v["runs"], v["balls"]), pct(v["dots"], v["balls"]), pct(v["bnd"], v["balls"])
    return pool


def summarise_batting(user, bl, inns, raw, batting_csv):
    B = len(bl)
    R = sum(d["runs"] for d in bl)
    outs = sum(1 for i in inns if not i["not_out"])
    fours, sixes = sum(d["runs"] == 4 for d in bl), sum(d["runs"] == 6 for d in bl)
    dots = sum(d["runs"] == 0 for d in bl)
    dist = {"Dot": dots - sum(d["wicket"] for d in bl), "1": 0, "2": 0, "3": 0, "4": fours, "6": sixes, "Out": sum(d["wicket"] for d in bl)}
    for d in bl:
        if d["runs"] in (1, 2, 3):
            dist[str(d["runs"])] += 1

    stage = lambda d: ("Balls 1-10" if d["faced_before"] < 10 else "Balls 11-20" if d["faced_before"] < 20
                       else "Balls 21-30" if d["faced_before"] < 30 else "Balls 31+")
    after = {"dot": defaultdict(int), "two_dots": defaultdict(int), "boundary": defaultdict(int)}
    best_dots = 0
    for i in inns:
        seq = [d for d in bl if d["match"] == i["match"] and d["inning"] == i["inning"]]
        cur = 0
        for k, d in enumerate(seq):
            cur = cur + 1 if d["runs"] == 0 else 0
            best_dots = max(best_dots, cur)
            if k == 0:
                continue
            o = "Out" if d["wicket"] else "Boundary" if d["runs"] in (4, 6) else "Dot" if d["runs"] == 0 else "Runs"
            if seq[k - 1]["runs"] == 0:
                after["dot"][o] += 1
                if k >= 2 and seq[k - 2]["runs"] == 0:
                    after["two_dots"][o] += 1
            if seq[k - 1]["runs"] in (4, 6):
                after["boundary"][o] += 1
        # worm: cumulative runs by ball faced
        run = 0
        i["worm"] = [0]
        for d in seq:
            run += d["runs"]
            i["worm"].append(run)

    dismissals = []
    for i in inns:
        seq = [d for d in bl if d["match"] == i["match"] and d["inning"] == i["inning"]]
        w = next((d for d in seq if d["wicket"]), None)
        if w:
            dismissals.append({**{k: w[k] for k in ("match", "inning", "over", "ball", "out_type", "bowler_name",
                                                    "bowler_type", "fielder_name", "faced_before", "runs_before",
                                                    "score_before", "wkts_before", "commentary")},
                               "short": i["short"], "last6": [d["runs"] for d in seq[-7:-1]]})

    covered = sum(1 for d in bl if d["bowler_type"])
    pool = tournament_batting_pool(raw)
    me = pool.get(user)
    with open(batting_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    runs_rank = sorted(rows, key=lambda r: -int(r["Runs"]))
    comp = {"pool": len(pool),
            "sr_rank": [sorted(pool, key=lambda u: -pool[u]["sr"]).index(user) + 1 if me else None, len(pool)],
            "dot_rank": [sorted(pool, key=lambda u: pool[u]["dot_pct"]).index(user) + 1 if me else None, len(pool)],
            "bnd_rank": [sorted(pool, key=lambda u: -pool[u]["bnd_pct"]).index(user) + 1 if me else None, len(pool)],
            "runs_rank": [next(k for k, r in enumerate(runs_rank, 1) if r["Username"] == user), len(rows)],
            "pool_sr": pct(sum(v["runs"] for v in pool.values()), sum(v["balls"] for v in pool.values())),
            "pool_dot_pct": pct(sum(v["dots"] for v in pool.values()), sum(v["balls"] for v in pool.values())),
            "pool_bnd_pct": pct(sum(v["bnd"] for v in pool.values()), sum(v["balls"] for v in pool.values()))}

    by_gender = group(bl, lambda d: {"male": "Boys", "female": "Girls"}.get(d["bowler_gender"]), "runs")
    return {
        "totals": {"innings": len(inns), "not_outs": len(inns) - outs, "runs": R, "balls": B, "outs": outs,
                   "avg": round(R / outs, 2) if outs else None, "sr": pct(R, B), "fours": fours, "sixes": sixes,
                   "dots": dots, "dot_pct": pct(dots, B), "bnd_pct": pct(fours + sixes, B),
                   "balls_per_bnd": round(B / (fours + sixes), 1) if fours + sixes else None,
                   "bnd_run_share": pct(fours * 4 + sixes * 6, R),
                   "rotation_pct": pct(sum(1 for d in bl if d["runs"] in (1, 2, 3)), B),
                   "hs": max(i["runs"] for i in inns), "fifties": sum(i["runs"] >= 50 for i in inns),
                   "longest_dot_streak": best_dots},
        "innings": inns, "distribution": dist,
        "by_stage": sorted(group(bl, stage, "runs"), key=lambda r: r["key"]),
        "by_phase": group(bl, lambda d: phase(d["over"]), "runs"),
        "by_ball": sorted(group(bl, lambda d: d["ball"], "runs"), key=lambda r: r["key"]),
        "by_gender": by_gender if len(by_gender) > 1 else [],
        "by_type": group(bl, lambda d: d["bowler_type"], "runs") if covered >= 0.9 * B else [],
        "type_coverage": pct(covered, B),
        "after": {k: dict(v) for k, v in after.items()},
        "dismissals": dismissals,
        "matchups": sorted(group(bl, lambda d: d["bowler_name"], "runs"), key=lambda r: (-r["balls"], -r["runs"])),
        "comparison": comp, "me_pool": me, "deliveries": bl,
    }


# ============================================================ main
def player_header(user, raw, role):
    name = team = ""
    bat, bowl = [], []
    for m in raw.values():
        nm, _, _ = match_context(m)
        for inn in m["innings"]:
            if any(b["batsmanName"] == user for b in inn["batsManDetail"]):
                team = inn["battingTeam"]
        if not name and nm(user) != user:
            name = nm(user)
        prof = m["profiles"].get(user) or {}
        bat, bowl = bat or prof.get("bat", []), bowl or prof.get("bowl", [])
    style = lambda skills: ", ".join(s.replace("_", " ").capitalize() for s in skills if "all_rounder" not in s)
    return {"name": name or user, "team": TEAM_FIX.get(team, team), "username": user, "role": role,
            "batting_style": style(bat), "bowling_style": style(bowl)}


if __name__ == "__main__":
    os.makedirs("player_data", exist_ok=True)
    raw = match_cache.load_matches(match_cache.played_match_ids(), refresh="--refresh" in sys.argv)
    with open("test20_match_results.csv", encoding="utf-8") as f:
        results = {r["Match ID"]: r for r in csv.DictReader(f)}

    for p in PLAYERS:
        head = player_header(p["username"], raw, p["role"])
        if p.get("name"):
            head["name"] = p["name"]
        if p["role"] == "bowling":
            dl, spells = analyse_bowling(p["username"], raw, results)
            out = summarise_bowling(p["username"], dl, spells, "test20_bowling_stats.csv")
            t = out["totals"]
            print(f"{head['name']}: {len(spells)} spells, {t['overs']} ov, {t['wkts']}/{t['runs']}, econ {t['econ']}, dots {t['dot_pct']}%")
            for s in spells:
                mine = [d for d in dl if d["match"] == s["match"]]
                assert sum(d["conceded"] for d in mine) == s["figures"]["runs"], ("runs mismatch", s["match"])
                assert sum(d["wicket"] for d in mine) == s["figures"]["wkts"], ("wkts mismatch", s["match"])
        else:
            bl, inns = analyse_batting(p["username"], raw, results)
            out = summarise_batting(p["username"], bl, inns, raw, "test20_batting_stats.csv")
            t = out["totals"]
            print(f"{head['name']}: {t['innings']} inns, {t['runs']} runs off {t['balls']}, SR {t['sr']}, avg {t['avg']}")
            for i in inns:
                assert i["check"] == {"runs": i["runs"], "balls": i["balls"]}, ("scorecard mismatch", i["match"], i["check"], i["runs"], i["balls"])
        out["player"] = head
        with open(f"player_data/{p['slug']}.json", "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, ensure_ascii=False)
    print("All player figures reconcile with the official scorecards.")
