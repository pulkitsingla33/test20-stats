"""Build docs/<slug>.html for every player in players.py from player_data/<slug>.json.

Run analyze_player.py first. The strengths and weaknesses are chosen by rules: each statement is
included only when that player's numbers support it, and every number in it is computed here.
"""
import json
import os

from players import PLAYERS


def econ(runs, balls):
    return round(runs * 6 / balls, 2) if balls else 0.0


def sr(runs, balls):
    return round(runs * 100 / balls, 1) if balls else 0.0


def agg(name, sel, runs_key):
    b = len(sel)
    r = sum(d[runs_key] for d in sel)
    return {"key": name, "balls": b, "runs": r, "wkts": sum(d["wicket"] for d in sel),
            "dots": sum(d[runs_key] == 0 for d in sel), "fours": sum(d["runs"] == 4 for d in sel),
            "sixes": sum(d["runs"] == 6 for d in sel), "econ": econ(r, b), "sr": sr(r, b),
            "dot_pct": round(sum(d[runs_key] == 0 for d in sel) * 100 / b, 1) if b else 0}


def ordered(rows, order):
    return sorted(rows, key=lambda r: order.index(r["key"]) if r["key"] in order else 99)


PHASES = ["Powerplay (1-6)", "Middle (7-15)", "Death (16-20)"]


HOWTXT = {"catch": "Caught", "caught": "Caught", "bowled": "Bowled", "lbw": "LBW", "stumped": "Stumped",
          "runOut": "Run out", "hitWicket": "Hit wicket", "caughtAndBowled": "Caught and bowled"}


def times(n):
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def plural(n, word, many=None):
    return f"{n} {word if n == 1 else (many or word + 's')}"


# ============================================================ BOWLING
def bowling(D):
    T, C, dl, sp = D["totals"], D["comparison"], D["deliveries"], D["spells"]
    name = D["player"]["name"].split()[0]
    for s in sp:
        mine = [d for d in dl if d["match"] == s["match"]]
        e = econ(s["figures"]["runs"], s["figures"]["balls"])
        if s["target"]:
            f = mine[0]
            rr = round(f["need"] * 6 / f["balls_left"], 2)
            s["req_rate"] = rr
            s["context"] = (f"Came on with {s['batting_team']} needing {f['need']} from {f['balls_left']} balls "
                            f"(required rate {rr}). He went at {e}, {'below' if e < rr else 'above'} the asking rate. {s['result']}.")
        else:
            pp = [o for o in s["overs_list"] if o <= 6]
            s["context"] = ((f"Bowled in innings {s['inning']}" + (f", with {plural(len(pp), 'over')} in the powerplay" if pp else "") + ". ")
                            + f"{s['batting_team']} made {s['innings_score']}. {s['result']}.")

    first_ids = {(o["match"], o["over"]) for o in D["overs"] if o["spell_over"] == 1}
    first = agg("First over of a spell", [d for d in dl if (d["match"], d["over"]) in first_ids], "conceded")
    later = agg("Later overs of a spell", [d for d in dl if (d["match"], d["over"]) not in first_ids], "conceded")
    D["splits"] = [
        {"title": "Phase of the innings", "rows": ordered(D["by_phase"], PHASES)},
        {"title": "Batter at the crease", "rows": ordered(D["by_state"], ["New batter (0-9 balls)", "Set batter (10+ balls)"])},
        {"title": "Match situation", "rows": [r for r in (agg("Setting a total", [d for d in dl if not d["target"]], "conceded"),
                                                          agg("Defending in a chase", [d for d in dl if d["target"]], "conceded")) if r["balls"]]},
        {"title": "Spell", "rows": [first, later]},
    ]

    S, W = [], []
    bnd = T["fours"] + T["sixes"]
    # dot balls
    if T["dot_pct"] >= C["pool_dot_pct"] + 3:
        S.append(f"<b>Builds pressure with dot balls.</b> {T['dots']} of his {T['balls']} balls ({T['dot_pct']}%) were dots"
                 + (f", #{C['dot_rank'][0]} of {C['pool']} regular bowlers" if C['dot_rank'][0] else "") + f" (average {C['pool_dot_pct']}%).")
    elif T["dot_pct"] <= C["pool_dot_pct"] - 3:
        W.append(f"<b>Not enough dot balls.</b> {T['dot_pct']}% dots against a tournament average of {C['pool_dot_pct']}%"
                 + (f" (#{C['dot_rank'][0]} of {C['pool']})." if C['dot_rank'][0] else "."))
    # economy
    if T["econ"] <= C["pool_econ"] - 0.4:
        S.append(f"<b>Economical.</b> {T['econ']} an over" + (f", #{C['econ_rank'][0]} of {C['pool']} regular bowlers" if C['econ_rank'][0] else "") + f" (average {C['pool_econ']}).")
    elif T["econ"] >= C["pool_econ"] + 0.4:
        W.append(f"<b>Expensive overall.</b> {T['econ']} an over against a tournament average of {C['pool_econ']}" + (f" (#{C['econ_rank'][0]} of {C['pool']})." if C['econ_rank'][0] else "."))
    # versus rest of attack
    cheaper = [s for s in sp if s["others_econ"] and econ(s["figures"]["runs"], s["figures"]["balls"]) < s["others_econ"]]
    if cheaper and len(cheaper) >= len(sp) / 2:
        S.append(f"<b>Cheaper than his teammates in {len(cheaper)} of {len(sp)} matches.</b> "
                 + "; ".join(f"{econ(s['figures']['runs'], s['figures']['balls'])} vs {s['others_econ']} on {s['short']}" for s in cheaper) + ".")
    # spell shape
    so = {r["key"]: r for r in D["by_spell_over"]}
    if first["econ"] - later["econ"] >= 1.5:
        fb = first['fours'] + first['sixes']
        W.append(f"<b>Expensive first overs.</b> His first over of a spell has cost {first['econ']} an over, with "
                 + (f"all {bnd} of his boundaries." if fb == bnd and bnd > 1 else f"{fb} of his {bnd} boundaries."))
        S.append(f"<b>Settles into a spell.</b> After the first over his economy drops to {later['econ']}.")
    elif later["econ"] - first["econ"] >= 1.5:
        S.append(f"<b>Strong opening overs.</b> His first over of a spell costs only {first['econ']} an over "
                 f"({first['runs']} runs in {first['balls'] // 6} overs).")
        last = so.get(max(so))
        if last and last["econ"] >= later["econ"] + 1:
            W.append(f"<b>Fades late in a spell.</b> Economy rises over by over to {last['econ']} in his {['1st','2nd','3rd','4th'][last['key'] - 1]} over, "
                     f"where he gave up {last['fours'] + last['sixes']} boundaries.")
    # phases with at least 2 overs
    ph = [r for r in D["by_phase"] if r["balls"] >= 12]
    if len(ph) >= 2:
        best, worst = min(ph, key=lambda r: r["econ"]), max(ph, key=lambda r: r["econ"])
        if worst["econ"] - best["econ"] >= 1.5:
            S.append(f"<b>Best in the {best['key'].split(' (')[0].lower()} overs.</b> Economy {best['econ']} with {plural(best['wkts'], 'wicket')} in that phase.")
            W.append(f"<b>{worst['key'].split(' (')[0]} overs cost more.</b> {worst['balls'] // 6} overs went at {worst['econ']} "
                     f"with {plural(worst['fours'] + worst['sixes'], 'boundary', 'boundaries')}.")
    # new vs set batters
    st = {r["key"].split()[0]: r for r in D["by_state"]}
    if "New" in st and "Set" in st:
        n, s_ = st["New"], st["Set"]
        set_w = [w for w in D["wickets"] if w["batter_balls_before"] >= 10]
        if s_["econ"] - n["econ"] >= 1.5:
            S.append(f"<b>Tough on new batters.</b> Economy {n['econ']} against batters in their first 10 balls.")
            sb_ = s_['fours'] + s_['sixes']
            W.append(f"<b>Set batters get after him.</b> Once a batter has faced 10 balls, his economy rises to {s_['econ']} "
                     + (f"(all {bnd} boundaries)." if sb_ == bnd and bnd > 1 else f"({sb_} of {bnd} boundaries)."))
        elif n["econ"] - s_["econ"] >= 1.5:
            W.append(f"<b>New batters get away.</b> Economy {n['econ']} against batters in their first 10 balls, "
                     f"with {n['fours'] + n['sixes']} of the {bnd} boundaries.")
            S.append(f"<b>Removes set batters.</b> Economy {s_['econ']} once a batter has faced 10 balls"
                     + (", and he dismissed " + ", ".join(f"{w['batter_name']} ({w['batter_runs_before']} off {w['batter_balls_before']})" for w in set_w) if set_w else "") + ".")
        elif set_w:
            S.append(f"<b>Removes set batters.</b> " + ", ".join(f"{w['batter_name']} ({w['batter_runs_before']} off {w['batter_balls_before']})" for w in set_w) + ".")
    # wickets
    if T["sr"] and T["sr"] <= 18:
        S.append(f"<b>Takes wickets regularly.</b> One every {T['sr']} balls.")
    elif not T["wkts"] or T["sr"] >= 24:
        W.append(f"<b>Not taking enough wickets.</b> {plural(T['wkts'], 'wicket')} in {T['overs']} overs"
                 + (f", one every {T['sr']} balls" if T["wkts"] else "") + (f" (#{C['wkts_rank'][0]} of {C['pool']} for wickets)." if C['wkts_rank'][0] else "."))
    # response to boundaries
    ab = D["after"].get("boundary", {})
    ab_tot, ab_good = sum(ab.values()), ab.get("Dot", 0) + ab.get("W", 0)
    if ab_tot >= 4:
        if ab_good / ab_tot >= 0.5:
            S.append(f"<b>Bounces back after being hit.</b> The ball after a boundary was a dot or a wicket {ab_good} times out of {ab_tot}.")
        elif ab_good / ab_tot <= 0.35:
            W.append(f"<b>No reset after a boundary.</b> The next ball was a dot or a wicket only {ab_good} times out of {ab_tot}.")
    # extras
    ex = T["wides"] + T["noballs"]
    if ex * 48 <= T["balls"]:
        S.append(f"<b>Disciplined.</b> " + ("No wides or no-balls" if not ex else f"{plural(T['wides'], 'wide')} and {plural(T['noballs'], 'no-ball')}") + f" in {T['balls']} balls.")
    elif ex * 24 >= T["balls"]:
        W.append(f"<b>Too many extras.</b> {plural(T['wides'], 'wide')} and {plural(T['noballs'], 'no-ball')} in {T['overs']} overs.")
    # boundary profile
    if T["sixes"] >= T["fours"] and T["sixes"] >= 3:
        W.append(f"<b>Hit in the air.</b> {T['sixes']} sixes against {T['fours']} fours; boundaries are {T['bnd_run_share']}% of his runs conceded.")
    elif T["bnd_run_share"] >= 55:
        W.append(f"<b>Boundary balls.</b> {bnd} boundaries make up {T['bnd_run_share']}% of the runs he conceded, one every {T['balls_per_bnd']} balls.")
    # ball of the over
    bb = D["by_ball"]
    avg_ball = sum(b["runs"] for b in bb) / len(bb)
    worst_b, best_b = max(bb, key=lambda b: b["runs"]), min(bb, key=lambda b: b["runs"])
    if worst_b["runs"] >= 1.6 * avg_ball and worst_b["runs"] >= 12 and worst_b["balls"] >= 10:
        W.append(f"<b>Ball {worst_b['key']} of the over.</b> It has cost {worst_b['runs']} runs from {worst_b['balls']} balls "
                 f"({plural(worst_b['fours'], 'four')}, {plural(worst_b['sixes'], 'six', 'sixes')}), against just {best_b['runs']} off ball {best_b['key']}.")
    # one costly over-of-spell position not already covered
    said = {1} if first["econ"] - later["econ"] >= 1.5 else set()
    if later["econ"] - first["econ"] >= 1.5 and so:
        said.add(max(so))
    costly = [r for r in so.values() if r["balls"] >= 18 and r["econ"] >= T["econ"] + 3 and r["key"] not in said]
    if costly:
        r = max(costly, key=lambda r: r["econ"])
        W.append(f"<b>His {['1st','2nd','3rd','4th'][r['key'] - 1]} over of a spell.</b> It has cost {r['econ']} an over "
                 f"({r['runs']} runs in {r['balls'] // 6} overs, {plural(r['fours'] + r['sixes'], 'boundary', 'boundaries')}), "
                 f"against {T['econ']} overall.")
    # chase pressure
    chase_good = [s for s in sp if s.get("req_rate") and econ(s["figures"]["runs"], s["figures"]["balls"]) < s["req_rate"] - 1]
    if chase_good:
        S.append("<b>Squeezed a chase.</b> " + "; ".join(
            f"On {s['short']} the asking rate was {s['req_rate']} when he came on and he went at {econ(s['figures']['runs'], s['figures']['balls'])}" for s in chase_good) + ".")
    # singles after dots
    ad = D["after"].get("dot", {})
    ad_tot = sum(ad.values())
    if ad_tot >= 10 and ad.get("Runs", 0) / ad_tot >= 0.45:
        W.append(f"<b>Easy singles after dots.</b> After a dot the next ball went for runs {ad.get('Runs', 0)} times out of {ad_tot}; "
                 f"his longest run of dots was {T['longest_dot_streak']}.")
    # wickets that came after a six
    six_overs = {(d["match"], d["over"], d["ball"]) for d in dl if d["runs"] == 6}
    risky = [w for w in D["wickets"] if any((w["match"], w["over"], b) in six_overs for b in range(1, w["ball"]))]
    if D["wickets"] and len(risky) * 2 > len(D["wickets"]):
        W.append(f"<b>Wickets come at a price.</b> {len(risky)} of his {len(D['wickets'])} wickets came in an over where he had already been hit for six.")
    # matchups
    hit = [m for m in D["matchups"] if m["balls"] >= 6 and m["sr"] >= 150 and m["runs"] >= 12]
    quiet = [m for m in D["matchups"] if m["balls"] >= 8 and m["sr"] <= 60]
    if hit:
        W.append("<b>Targeted by.</b> " + "; ".join(f"{m['key']} ({m['runs']} off {m['balls']})" for m in hit[:2]) + ".")
    if quiet:
        S.append("<b>Kept quiet.</b> " + "; ".join(f"{m['key']} ({m['runs']} off {m['balls']}, {m['dots']} dots)" for m in quiet[:3]) + ".")
    return S, W


# ============================================================ BATTING
def batting(D):
    T, C, bl, inns = D["totals"], D["comparison"], D["deliveries"], D["innings"]
    for i in inns:
        e = i["entry"] or {}
        start = "Opened the innings" if e.get("over") == 1 and e.get("ball") == 1 else f"Came in at {e.get('score')}/{e.get('wkts')} in over {e.get('over')}"
        if i["not_out"]:
            end = "and was not out"
        else:
            end = f"and was out in over {i['out_over']}"
        chase = f" Chasing {i['target']}." if i["target"] else ""
        i["context"] = f"{start} {end}, with {i['share']}% of the team's {i['team_total']}.{chase} {i['result']}."

    D["splits"] = [
        {"title": "Stage of his innings", "rows": D["by_stage"]},
        {"title": "Phase of the team innings", "rows": ordered(D["by_phase"], PHASES)},
        {"title": "Match situation", "rows": [r for r in (agg("Setting a total", [d for d in bl if not d["target"]], "runs"),
                                                          agg("Chasing", [d for d in bl if d["target"]], "runs")) if r["balls"]]},
    ]
    if D["by_gender"]:
        D["splits"].append({"title": "Bowler", "rows": D["by_gender"]})
    if D["by_type"]:
        D["splits"].append({"title": "Bowling type", "rows": D["by_type"]})

    S, W = [], []
    bnd = T["fours"] + T["sixes"]
    if T["sr"] >= C["pool_sr"] + 5:
        S.append(f"<b>Scores quickly.</b> Strike rate {T['sr']}" + (f", #{C['sr_rank'][0]} of {C['pool']} batters with 40+ balls" if C['sr_rank'][0] else "") + f" (tournament average {C['pool_sr']}).")
    elif T["sr"] <= C["pool_sr"] - 5:
        W.append(f"<b>Scoring rate.</b> Strike rate {T['sr']} against a tournament average of {C['pool_sr']}.")
    if T["bnd_pct"] >= C["pool_bnd_pct"] + 2.5:
        S.append(f"<b>Finds the boundary.</b> A boundary every {T['balls_per_bnd']} balls ({T['fours']} fours, {T['sixes']} sixes); "
                 f"{round(T['bnd_pct'])}% of his balls go to the rope against {C['pool_bnd_pct']}% for the tournament" + (f" (#{C['bnd_rank'][0]} of {C['pool']})." if C['bnd_rank'][0] else "."))
    if T["dot_pct"] >= C["pool_dot_pct"] + 2:
        W.append(f"<b>Too many dot balls.</b> {T['dot_pct']}% of balls faced were dots (tournament average {C['pool_dot_pct']}%); "
                 f"his longest run of dots was {T['longest_dot_streak']}.")
    elif T["dot_pct"] <= C["pool_dot_pct"] - 3:
        S.append(f"<b>Keeps the scoreboard moving.</b> Only {T['dot_pct']}% dot balls (tournament average {C['pool_dot_pct']}%).")
    if T["bnd_run_share"] >= 60:
        W.append(f"<b>Relies on boundaries.</b> {T['bnd_run_share']}% of his runs came in fours and sixes; "
                 f"he turned only {T['rotation_pct']}% of balls into singles or twos.")
    # starts not converted
    starts = [i for i in inns if i["balls"] >= 10 and i["runs"] < 50 and not i["not_out"]]
    if len(starts) >= 2:
        W.append(f"<b>Getting in, then getting out.</b> {len(starts)} of his {len(inns)} innings ended between "
                 f"{min(i['balls'] for i in starts)} and {max(i['balls'] for i in starts)} balls without reaching 50 "
                 f"(" + ", ".join(f"{i['runs']} off {i['balls']}" for i in starts) + ").")
    big = [i for i in inns if i["runs"] >= 30]
    if big:
        S.append(("<b>Has made big scores.</b> " if len(big) > 1 else "<b>Has made a big score.</b> ") + ", ".join(f"{i['runs']} off {i['balls']} v {i['opponent']} ({i['short']})" for i in big) + ".")
    # stage of innings
    stg = {r["key"]: r for r in D["by_stage"]}
    s1, s2 = stg.get("Balls 1-10"), stg.get("Balls 11-20")
    if s1 and s1["sr"] >= T["sr"] and s1["balls"] >= 15:
        S.append(f"<b>Fast starter.</b> Strike rate {s1['sr']} in his first 10 balls, with {s1['fours'] + s1['sixes']} boundaries "
                 f"and {plural(s1['wkts'], 'dismissal')}.")
    elif s1 and s1["sr"] <= T["sr"] - 20:
        W.append(f"<b>Takes time to get going.</b> Strike rate {s1['sr']} in his first 10 balls, against {T['sr']} overall"
                 + (f" (still above the tournament average of {C['pool_sr']})." if s1['sr'] > C['pool_sr'] else "."))
    if s2 and s2["balls"] >= 15 and s2["sr"] <= T["sr"] - 15:
        W.append(f"<b>Stalls after the first 10 balls.</b> From ball 11 to 20 his strike rate drops to {s2['sr']}"
                 + (f" (from {s1['sr']} in his first 10)" if s1 else "") + f", with {s2['dot_pct']}% dots"
                 + (f", and he was out {times(s2['wkts'])} in that stretch." if s2['wkts'] else "."))
    late = [r for r in D["by_stage"] if r["key"] in ("Balls 21-30", "Balls 31+")]
    if late:
        lt = agg("late", [d for d in bl if d["faced_before"] >= 20], "runs")
        if lt["balls"] >= 10 and lt["sr"] >= T["sr"] + 15:
            S.append(f"<b>Accelerates once set.</b> After 20 balls his strike rate climbs to {lt['sr']}.")
    # phase
    ph = [r for r in D["by_phase"] if r["balls"] >= 15]
    if len(ph) >= 2:
        best, worst = max(ph, key=lambda r: r["sr"]), min(ph, key=lambda r: r["sr"])
        if best["sr"] - worst["sr"] >= 15:
            S.append(f"<b>Better in the {best['key'].split(' (')[0].lower()} overs.</b> Strike rate {best['sr']} in that phase.")
            W.append(f"<b>Slower in the {worst['key'].split(' (')[0].lower()} overs.</b> Strike rate {worst['sr']} with {worst['dot_pct']}% dots"
                     + (", when the field is up." if worst["key"].startswith("Power") else "."))
    # response to dots
    td = D["after"].get("two_dots", {})
    td_tot = sum(td.values())
    if td_tot >= 6:
        if td.get("Boundary", 0) / td_tot >= 0.2:
            S.append(f"<b>Hits back under pressure.</b> After two dots in a row he found the boundary {td.get('Boundary', 0)} times out of {td_tot}.")
        if td.get("Dot", 0) / td_tot >= 0.45:
            W.append(f"<b>Gets stuck.</b> After two dots in a row, the next ball was another dot {td.get('Dot', 0)} times out of {td_tot}.")
    # dismissals
    if len(D["dismissals"]) >= 2:
        caught = [d for d in D["dismissals"] if d["out_type"] in ("catch", "caught", "caughtAndBowled")]
        if len(caught) == len(D["dismissals"]):
            W.append(f"<b>Out in the air.</b> " + ("Both dismissals were catches." if len(caught) == 2 else f"All {len(caught)} dismissals were catches."))
    early = [d for d in D["dismissals"] if d["faced_before"] < 5]
    if early:
        W.append("<b>Vulnerable early.</b> " + "; ".join(
            f"{HOWTXT.get(d['out_type'], d['out_type'])} for {d['runs_before']} off {d['faced_before'] + 1} ball{'s' if d['faced_before'] else ''} on {d['short']}"
            + (f" by {d['bowler_name']}" if d['out_type'] != 'runOut' else "") for d in early) + ".")
    # ball of over
    bb = [b for b in D["by_ball"] if b["balls"] >= 12]
    if bb:
        lo, hi = min(bb, key=lambda b: b["sr"]), max(bb, key=lambda b: b["sr"])
        if T["sr"] - lo["sr"] >= 35:
            W.append(f"<b>Ball {lo['key']} of the over.</b> Strike rate {lo['sr']} with {lo['dot_pct']}% dots, against {hi['sr']} on ball {hi['key']}.")
    # matchups
    dom = [m for m in D["matchups"] if m["balls"] >= 6 and m["sr"] >= 150]
    stuck = [m for m in D["matchups"] if m["balls"] >= 6 and m["sr"] <= 60]
    if dom:
        S.append("<b>Took on.</b> " + "; ".join(f"{m['key']} ({m['runs']} off {m['balls']})" for m in dom[:3]) + ".")
    if stuck:
        W.append("<b>Tied down by.</b> " + "; ".join(f"{m['key']} ({m['runs']} off {m['balls']}, {m['dots']} dots)" for m in stuck[:3]) + ".")
    return S, W


SKELETON = ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n"
            "<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}"
            "body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>\n")

if __name__ == "__main__":
    os.makedirs("docs", exist_ok=True)
    names = {}
    for q in PLAYERS:
        with open(f"player_data/{q['slug']}.json", encoding="utf-8") as f:
            names[q["slug"]] = q.get("name") or json.load(f)["player"]["name"]
    for p in PLAYERS:
        with open(f"player_data/{p['slug']}.json", encoding="utf-8") as f:
            D = json.load(f)
        S, W = (bowling if p["role"] == "bowling" else batting)(D)
        D["insights"] = {"strengths": S, "weaknesses": W}
        with open(f"player_{p['role']}_template.html", encoding="utf-8") as f:
            tpl = f.read()
        title = f"{D['player']['name']} {'Bowling' if p['role'] == 'bowling' else 'Batting'}"
        groups = []
        for role, label in (("bowling", "Bowling"), ("batting", "Batting")):
            opts = "".join(f'<option value="{q["slug"]}"{" selected" if q["slug"] == p["slug"] else ""}>{names[q["slug"]]}</option>'
                           for q in PLAYERS if q["role"] == role)
            if opts:
                groups.append(f'<optgroup label="{label}">{opts}</optgroup>')
        page = (tpl.replace("__TITLE__", title).replace("__PLAYER_OPTIONS__", "".join(groups))
                .replace("__DATA__", json.dumps(D, ensure_ascii=False).replace("</", "<\\/")))
        with open(f"docs/{p['slug']}.html", "w", encoding="utf-8") as f:
            f.write(SKELETON + page + "\n</html>\n")
        print(f"\n== docs/{p['slug']}.html")
        for s in S:
            print("  +", s)
        for w in W:
            print("  -", w)
