"""
Ball-by-ball bowling analytics for one player, from the match pages on test20.gullyball.com.

Usage:  .venv\\Scripts\\python analyze_player.py
Writes player_data/<slug>.json, which build_player_page.py turns into docs/<slug>.html.
"""
import csv
import json
import os
import sys
from collections import defaultdict

from playwright.sync_api import sync_playwright

import extract_test20_stats as x

PLAYER = "ttqaauschirags05"          # Chirag Singla (Australasia)
SLUG = "chirag-singla"
MATCHES = ["20004991", "20004899", "20004873"]   # 14 Nov, 18 Nov, 22 Nov


def fetch(match_ids):
    out = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        for mid in match_ids:
            page.goto(f"{x.BASE_URL}match/{mid}", wait_until="load", timeout=90000)
            data = x.rsc_payload(page.content())
            innings = next(x.json_after(data, "innings"), [])
            profiles = next(x.json_after(data, "playerProfiles", "{"), {})
            # keep only what the analysis needs (profiles also hold phone numbers)
            slim = {u: {"name": x.full_name(v.get("name")), "gender": v.get("gender"),
                        "bat": ((v.get("cricketSkills") or {}).get("batting") or {}).get("skills", []),
                        "bowl": ((v.get("cricketSkills") or {}).get("bowling") or {}).get("skills", [])}
                    for u, v in profiles.items()}
            names = x.build_name_map(data)
            # team sheets carry gender for every squad member (scorecards sometimes leave it blank)
            import re
            genders = dict(re.findall(r'"playername":"([^"]+)"[^{}]*?"gender":"(male|female)"', data))
            out[mid] = {"innings": innings, "profiles": slim, "names": names, "genders": genders}
            print(f"fetched {mid}: {len(innings)} innings, {len(slim)} profiles")
        browser.close()
    return out


def pct(a, b, nd=1):
    return round(a * 100 / b, nd) if b else 0.0


def analyse(raw, results):
    first = raw[MATCHES[0]]
    me_prof = next((m["profiles"].get(PLAYER) for m in raw.values() if m["profiles"].get(PLAYER)), {})
    deliveries, spells = [], []

    for mid in MATCHES:
        m = raw[mid]
        names, prof = m["names"], m["profiles"]
        nm = lambda u: prof.get(u, {}).get("name") or names.get(u, u)
        inns = m["innings"]
        totals = {i["inningId"]: x.to_int(i["inningRun"]) for i in inns}
        gender_of = dict(m.get("genders", {}))
        for i in inns:
            for b in i["batsManDetail"]:
                if b.get("gender"):
                    gender_of[b["batsmanName"]] = b["gender"]
            for b in i["bowlerDetail"]:
                if b.get("gender"):
                    gender_of.setdefault(b["bowlerName"], b["gender"])
        for inn in inns:
            mine = [(o, b) for o in inn.get("overDetail", []) for b in o.get("balls", []) if b.get("bowler") == PLAYER]
            if not mine:
                continue
            inn_id = inn["inningId"]
            target = None
            if inn_id == "4":
                bat_team = inn["battingTeam"]
                agg_bat = sum(totals[i["inningId"]] for i in inns if i["battingTeam"] == bat_team and i["inningId"] != "4")
                agg_bowl = sum(totals[i["inningId"]] for i in inns if i["battingTeam"] != bat_team)
                target = agg_bowl - agg_bat + 1
            base = 0  # currentScore is per innings

            # other bowlers in this innings
            others_r = others_b = 0
            for bd in inn["bowlerDetail"]:
                if bd["bowlerName"] != PLAYER:
                    others_r += x.to_int(bd["bowlerRun"])
                    others_b += x.to_int(bd["bowlerBall"])
            mine_bd = next(bd for bd in inn["bowlerDetail"] if bd["bowlerName"] == PLAYER)

            # every delivery of the innings in order, to know the batter's state and match situation
            prev_score, prev_wkts = base, 0
            all_balls = [(o, b) for o in inn.get("overDetail", []) for b in o.get("balls", [])]
            score_before = {}
            for o, b in all_balls:
                score_before[id(b)] = (prev_score, prev_wkts)
                prev_score, prev_wkts = x.to_int(b.get("currentScore")), x.to_int(b.get("currentWicket"))

            for o, b in mine:
                over_no = x.to_int(o.get("overName"))
                sb, wb = score_before[id(b)]
                bats_runs = x.to_int(b.get("ballrun")) if b.get("ballrun", "").isdigit() else 0
                wides = [e for e in b.get("wide_noBall", []) if e.get("type") == "Wide"]
                nbs = [e for e in b.get("wide_noBall", []) if e.get("type") != "Wide"]
                out_type = b.get("outType") or ""
                is_wkt = out_type in ("catch", "bowled", "lbw", "stumped", "hitWicket", "caughtAndBowled", "caught")
                striker = b.get("batsMan")
                sd = b.get("strikerDetails") or {}
                faced_before = max(0, x.to_int(sd.get("ballsPlayed")) - 1)
                runs_before = max(0, x.to_int(sd.get("runsScored")) - bats_runs)
                p = prof.get(striker, {})
                legal_runs_in_score = x.to_int(b.get("currentScore")) - sb
                extras = sum(x.to_int(e.get("run")) for e in b.get("wide_noBall", []))
                deliveries.append({
                    "match": mid, "inning": inn_id, "over": over_no, "ball": x.to_int(b.get("ballId")),
                    "batter": striker, "batter_name": nm(striker),
                    "gender": gender_of.get(striker, ""), "runs": bats_runs, "extras": extras,
                    "wides": len(wides), "noballs": len(nbs),
                    "conceded": bats_runs + extras,  # wides are stored on the legal ball that follows them
                    "wicket": is_wkt, "out_type": out_type, "fielder": b.get("catchTaken"),
                    "fielder_name": nm(b.get("catchTaken")) if b.get("catchTaken") not in (None, "null") else "",
                    "run_out": out_type == "runOut",
                    "batter_balls_before": faced_before, "batter_runs_before": runs_before,
                    "score_before": sb, "wkts_before": wb, "target": target,
                    "need": (target - sb) if target else None, "balls_left": (120 - ((over_no - 1) * 6 + x.to_int(b.get("ballId")) - 1)) if target else None,
                    "commentary": b.get("ballCommentary", ""),
                })
            res = results.get(mid, {})
            spells.append({
                "match": mid, "date": res.get("Date", ""), "inning": inn_id,
                "batting_team": x.team_name(inn["battingTeam"]) if hasattr(x, "team_name") else inn["battingTeam"],
                "result": res.get("Result", ""), "target": target,
                "overs_list": sorted({x.to_int(o.get("overName")) for o, _ in mine}),
                "figures": {"balls": x.to_int(mine_bd["bowlerBall"]), "runs": x.to_int(mine_bd["bowlerRun"]),
                            "wkts": x.to_int(mine_bd["bowlerWkt"]), "maidens": x.to_int(mine_bd["maiden"]),
                            "wides": x.to_int(mine_bd["wideBall"]), "noballs": x.to_int(mine_bd["noBall"])},
                "others_econ": round(others_r * 6 / others_b, 2) if others_b else None,
                "innings_score": f"{x.to_int(inn['inningRun'])}/{x.to_int(inn['inningWkt'])}",
            })
    return me_prof, deliveries, spells


def summarise(me_prof, dl, spells, bowling_csv):
    legal = [d for d in dl if not d["noballs"]]
    B = len(legal)
    R = sum(d["conceded"] for d in dl)
    W = sum(d["wicket"] for d in dl)
    dots = sum(1 for d in legal if d["conceded"] == 0)
    fours = sum(d["runs"] == 4 for d in dl)
    sixes = sum(d["runs"] == 6 for d in dl)
    bnd_runs = fours * 4 + sixes * 6

    def group(key_fn, rows=None):
        g = defaultdict(lambda: {"balls": 0, "runs": 0, "dots": 0, "wkts": 0, "fours": 0, "sixes": 0})
        for d in (rows or dl):
            k = key_fn(d)
            if k is None:
                continue
            s = g[k]
            legal_ball = not d["noballs"]
            s["balls"] += int(legal_ball)
            s["runs"] += d["conceded"]
            s["dots"] += int(legal_ball and d["conceded"] == 0)
            s["wkts"] += int(d["wicket"])
            s["fours"] += int(d["runs"] == 4)
            s["sixes"] += int(d["runs"] == 6)
        out = []
        for k, s in g.items():
            s.update(key=k, econ=round(s["runs"] * 6 / s["balls"], 2) if s["balls"] else None,
                     dot_pct=pct(s["dots"], s["balls"]), sr_against=pct(s["runs"], s["balls"]),
                     bnd_pct=pct(s["fours"] + s["sixes"], s["balls"]))
            out.append(s)
        return out

    # outcome distribution (per delivery, wides counted separately)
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

    # over-by-over
    overs = []
    for sp in spells:
        for i, ov in enumerate(sp["overs_list"], 1):
            rows = [d for d in dl if d["match"] == sp["match"] and d["over"] == ov]
            overs.append({"match": sp["match"], "date": sp["date"], "over": ov, "spell_over": i,
                          "runs": sum(d["conceded"] for d in rows), "wkts": sum(d["wicket"] for d in rows),
                          "dots": sum(1 for d in rows if d["conceded"] == 0),
                          "balls": [("wd " if d["wides"] else "") + ("W" if d["wicket"] else "." if d["runs"] == 0 else str(d["runs"]))
                                    for d in rows]})

    # sequences: what follows a boundary / a dot
    after = {"boundary": defaultdict(int), "dot": defaultdict(int), "two_dots": defaultdict(int)}
    for sp in spells:
        seq = [d for d in dl if d["match"] == sp["match"]]
        for i in range(1, len(seq)):
            nxt = seq[i]
            o = "W" if nxt["wicket"] else "Boundary" if nxt["runs"] in (4, 6) else "Dot" if nxt["conceded"] == 0 else "Runs"
            prev = seq[i - 1]
            if prev["runs"] in (4, 6) and prev["over"] == nxt["over"]:
                after["boundary"][o] += 1
            if prev["conceded"] == 0 and not prev["wicket"]:
                after["dot"][o] += 1
                if i >= 2 and seq[i - 2]["conceded"] == 0 and not seq[i - 2]["wicket"]:
                    after["two_dots"][o] += 1
    # longest dot streak
    best = cur = 0
    for sp in spells:
        cur = 0
        for d in (d for d in dl if d["match"] == sp["match"]):
            if d["conceded"] == 0:
                cur += 1
                best = max(best, cur)
            else:
                cur = 0

    # wickets
    wkts = []
    for i, d in enumerate(dl):
        if d["wicket"]:
            prev = [e for e in dl[:i] if e["match"] == d["match"]]
            since_bnd = 0
            for e in reversed(prev):
                if e["runs"] in (4, 6):
                    break
                since_bnd += 1
            wkts.append({k: d[k] for k in ("match", "over", "ball", "batter_name", "gender", "out_type",
                                            "fielder_name", "batter_runs_before", "batter_balls_before",
                                            "score_before", "wkts_before", "commentary")}
                        | {"prev_ball": (prev[-1]["runs"] if prev and prev[-1]["over"] == d["over"] else None)})
    run_outs = [{k: d[k] for k in ("match", "over", "ball", "batter_name", "fielder_name")} for d in dl if d["run_out"]]

    # batter matchups
    matchups = group(lambda d: d["batter_name"])
    for mu in matchups:
        mu["gender"] = next(d["gender"] for d in dl if d["batter_name"] == mu["key"])
    matchups.sort(key=lambda r: (-r["balls"], -r["runs"]))

    # tournament comparison (bowlers with at least 8 overs)
    with open(bowling_csv, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f)]
    for r in rows:
        w, _, p = r["Overs"].partition(".")
        r["_b"] = int(w) * 6 + int(p or 0)
    pool = [r for r in rows if r["_b"] >= 48]
    def rank(key, low_better):
        vals = sorted(pool, key=lambda r: float(r[key]) if r[key] not in ("-", "") else 1e9, reverse=not low_better)
        return next(i for i, r in enumerate(vals, 1) if r.get("Username") == PLAYER), len(vals)
    for r in pool:
        r["DotPct"] = round(int(r["Dots"]) * 100 / r["_b"], 1)
    mine_row = next((r for r in pool if r.get("Username") == PLAYER), None)
    comp = None
    if mine_row:
        comp = {
            "pool": len(pool),
            "econ_rank": rank("Econ", True), "dot_rank": rank("DotPct", False), "wkts_rank": rank("Wkts", False),
            "pool_econ": round(sum(int(r["Runs"]) for r in pool) * 6 / sum(r["_b"] for r in pool), 2),
            "pool_dot_pct": pct(sum(int(r["Dots"]) for r in pool), sum(r["_b"] for r in pool)),
            "all_econ": round(sum(int(r["Runs"]) for r in rows) * 6 / sum(r["_b"] for r in rows), 2),
            "all_dot_pct": pct(sum(int(r["Dots"]) for r in rows), sum(r["_b"] for r in rows)),
            "all_bnd_pct": None,
        }

    phase = lambda d: "Powerplay (1-6)" if d["over"] <= 6 else "Middle (7-15)" if d["over"] <= 15 else "Death (16-20)"
    state = lambda d: "New batter (0-9 balls)" if d["batter_balls_before"] < 10 else "Set batter (10+ balls)"
    spell_pos = {}
    for o in overs:
        spell_pos[(o["match"], o["over"])] = o["spell_over"]

    return {
        "player": {"name": "Chirag Singla", "team": "Australasia", "username": PLAYER,
                   "bowling_style": ", ".join(s.replace("_", " ") for s in me_prof.get("bowl", [])) or "",
                   "batting_style": ", ".join(s.replace("_", " ") for s in me_prof.get("bat", [])) or ""},
        "totals": {"balls": B, "overs": x.balls_to_overs(B), "runs": R, "wkts": W, "dots": dots,
                   "econ": round(R * 6 / B, 2), "avg": round(R / W, 2) if W else None, "sr": round(B / W, 1) if W else None,
                   "dot_pct": pct(dots, B), "fours": fours, "sixes": sixes, "bnd_pct": pct(fours + sixes, B),
                   "balls_per_bnd": round(B / (fours + sixes), 1) if fours + sixes else None,
                   "bnd_run_share": pct(bnd_runs, R), "wides": sum(d["wides"] for d in dl),
                   "noballs": sum(d["noballs"] for d in dl), "singles": sum(1 for d in dl if d["runs"] == 1 and not d["wicket"]),
                   "longest_dot_streak": best, "run_outs_while_bowling": len(run_outs)},
        "spells": spells, "overs": overs, "distribution": dist,
        "by_ball": sorted(group(lambda d: d["ball"]), key=lambda r: r["key"]),
        "by_phase": group(phase),
        "by_gender": group(lambda d: {"male": "Boys", "female": "Girls"}.get(d["gender"], "Unknown")),
        "by_state": group(state),
        "by_spell_over": sorted(group(lambda d: spell_pos[(d["match"], d["over"])]), key=lambda r: r["key"]),
        "after": {k: dict(v) for k, v in after.items()},
        "wickets": wkts, "run_outs": run_outs, "matchups": matchups, "comparison": comp,
        "deliveries": dl,
    }


if __name__ == "__main__":
    os.makedirs("player_data", exist_ok=True)
    raw_path = "player_data/raw_matches_full.json"
    if "--refresh" in sys.argv or not os.path.exists(raw_path):
        raw = fetch(MATCHES)
        with open(raw_path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
    with open(raw_path, encoding="utf-8") as f:
        raw = json.load(f)
    with open("test20_match_results.csv", encoding="utf-8") as f:
        results = {r["Match ID"]: r for r in csv.DictReader(f)}
    prof, dl, spells = analyse(raw, results)
    out = summarise(prof, dl, spells, "test20_bowling_stats.csv")
    with open(f"player_data/{SLUG}.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    print(json.dumps({k: out[k] for k in ("player", "totals", "distribution", "comparison", "after")}, indent=1))
    for k in ("by_ball", "by_phase", "by_gender", "by_state", "by_spell_over"):
        print(k, [(r["key"], r["balls"], r["runs"], r["econ"], r["dot_pct"], r["wkts"], r["fours"] + r["sixes"]) for r in out[k]])
    for s in out["spells"]:
        print(s)
    for o in out["overs"]:
        print(o["date"], o["over"], o["runs"], o["wkts"], " ".join(o["balls"]))
    for w in out["wickets"]:
        print(w)
    for m in out["matchups"]:
        print(m["key"], m["gender"], m["balls"], m["runs"], m["dots"], m["wkts"], m["fours"], m["sixes"])
