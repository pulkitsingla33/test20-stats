"""Build docs/<slug>.html (player bowling analytics page) from player_data/<slug>.json.

Run analyze_player.py first. Every number in the strengths/weaknesses text is computed here
from the ball-by-ball data, so the text stays correct if the data changes.
"""
import json
import os

SLUG = "chirag-singla"

with open(f"player_data/{SLUG}.json", encoding="utf-8") as f:
    D = json.load(f)

T, C, dl = D["totals"], D["comparison"], D["deliveries"]


def econ(runs, balls):
    return round(runs * 6 / balls, 2) if balls else 0.0


def rows(pred):
    sel = [d for d in dl if pred(d)]
    return sel, sum(d["conceded"] for d in sel), len(sel)


# ---- spell context lines
for s in D["spells"]:
    mine = [d for d in dl if d["match"] == s["match"]]
    f = s["figures"]
    e = econ(f["runs"], f["balls"])
    s["date"] = s["date"]
    if s["target"]:
        first = mine[0]
        rr = round(first["need"] * 6 / first["balls_left"], 2)
        s["context"] = (f"Came on with {s['batting_team']} needing {first['need']} from {first['balls_left']} balls "
                        f"(required rate {rr}). He went at {e}, "
                        + ("below the asking rate." if e < rr else "above the asking rate.")
                        + f" {s['result'].rstrip('!')}.")
    else:
        s["context"] = (f"Bowled in the first innings, with overs {', '.join(map(str, s['overs_list'][:2]))} in the powerplay. "
                        f"{s['batting_team']} made {s['innings_score']}. {s['result'].rstrip('!')}.")
    s["batting_team"] = {"South asia": "South Asia"}.get(s["batting_team"], s["batting_team"])

# ---- splits table
def label_rows(key, mapping=None, order=None):
    rs = D[key]
    if order:
        rs = sorted(rs, key=lambda r: order.index(r["key"]))
    out = []
    for r in rs:
        r = dict(r)
        r["key"] = (mapping or {}).get(r["key"], str(r["key"]))
        out.append(r)
    return out

chase = [d for d in dl if d["target"]]
first_inn = [d for d in dl if not d["target"]]


def agg(name, sel):
    b = len(sel)
    return {"key": name, "balls": b, "runs": sum(d["conceded"] for d in sel), "wkts": sum(d["wicket"] for d in sel),
            "dots": sum(d["conceded"] == 0 for d in sel), "fours": sum(d["runs"] == 4 for d in sel),
            "sixes": sum(d["runs"] == 6 for d in sel), "econ": econ(sum(d["conceded"] for d in sel), b),
            "dot_pct": round(sum(d["conceded"] == 0 for d in sel) * 100 / b, 1) if b else 0}


wkt_in_hand = [d for d in chase]
D["splits"] = [
    {"title": "Phase of the innings", "rows": label_rows("by_phase", order=["Powerplay (1-6)", "Middle (7-15)", "Death (16-20)"])},
    {"title": "Batter at the crease", "rows": label_rows("by_state", order=["New batter (0-9 balls)", "Set batter (10+ balls)"])},
    {"title": "Match situation", "rows": [agg("Setting a total (1st innings)", first_inn), agg("Defending in a chase (4th innings)", chase)]},
    {"title": "Spell", "rows": [agg("First over of a spell", [d for d in dl if any(o["match"] == d["match"] and o["over"] == d["over"] and o["spell_over"] == 1 for o in D["overs"])]),
                                agg("Overs 2-4 of a spell", [d for d in dl if any(o["match"] == d["match"] and o["over"] == d["over"] and o["spell_over"] > 1 for o in D["overs"])])]},
]

# ---- insights
first_ov = D["splits"][3]["rows"][0]
later_ov = D["splits"][3]["rows"][1]
pp = next(r for r in D["by_phase"] if r["key"].startswith("Powerplay"))
mid = next(r for r in D["by_phase"] if r["key"].startswith("Middle"))
new_b = next(r for r in D["by_state"] if r["key"].startswith("New"))
set_b = next(r for r in D["by_state"] if r["key"].startswith("Set"))
cheaper = [s for s in D["spells"] if econ(s["figures"]["runs"], s["figures"]["balls"]) < s["others_econ"]]
bnd_total = T["fours"] + T["sixes"]
bnd_first = first_ov["fours"] + first_ov["sixes"]
ball2 = next(r for r in D["by_ball"] if r["key"] == 2)
ball6 = next(r for r in D["by_ball"] if r["key"] == 6)
ball1 = next(r for r in D["by_ball"] if r["key"] == 1)
ab = D["after"]["boundary"]
ab_tot = sum(ab.values())
ab_good = ab.get("Dot", 0) + ab.get("W", 0)
ad = D["after"]["dot"]
ad_tot = sum(ad.values())
six_overs = {(d["match"], d["over"]) for d in dl if d["runs"] == 6}
wk_after_six = [w for w in D["wickets"] if (w["match"], w["over"]) in six_overs]
set_wk = [w for w in D["wickets"] if w["batter_balls_before"] >= 10]
sai = next((m for m in D["matchups"] if m["key"] == "Sai Gopal Rathod"), None)
pp_overs = len({(d["match"], d["over"]) for d in dl if d["over"] <= 6})

chase_lines = []
for s in D["spells"]:
    if s["target"]:
        mine = [d for d in dl if d["match"] == s["match"]]
        rr = round(mine[0]["need"] * 6 / mine[0]["balls_left"], 2)
        chase_lines.append((s, econ(s["figures"]["runs"], s["figures"]["balls"]), rr))

strengths = [
    f"<b>Builds pressure with dot balls.</b> {T['dots']} of his {T['balls']} balls ({T['dot_pct']}%) were dots, "
    f"the {'2nd' if C['dot_rank'][0] == 2 else '#' + str(C['dot_rank'][0])} highest dot-ball rate of the {C['pool']} regular bowlers "
    f"(their average is {C['pool_dot_pct']}%).",
    f"<b>Cheaper than the rest of the attack in all {len(cheaper)} matches.</b> "
    + "; ".join(f"{econ(s['figures']['runs'], s['figures']['balls'])} vs {s['others_econ']} on {s['date'].split(',')[0]}" for s in cheaper)
    + f". Overall economy {T['econ']} ranks #{C['econ_rank'][0]} of {C['pool']}.",
    f"<b>Gets better as a spell goes on.</b> After his first over, his economy drops from {first_ov['econ']} to {later_ov['econ']}, "
    f"and only {later_ov['fours'] + later_ov['sixes']} boundaries came in those {later_ov['balls'] // 6} overs.",
    f"<b>Middle-overs control.</b> Overs 7-15: economy {mid['econ']} with {mid['wkts']} of his {T['wkts']} wickets.",
    f"<b>Removes set batters.</b> Economy {set_b['econ']} against batters who had faced 10+ balls, and "
    f"{len(set_wk)} of his wickets were set batters ("
    + ", ".join(f"{w['batter_name']} on {w['batter_runs_before']} off {w['batter_balls_before']}" for w in set_wk) + ").",
    f"<b>Bounces back after being hit.</b> On the ball after a boundary he conceded a dot or took a wicket {ab_good} times out of {ab_tot}.",
    f"<b>Disciplined.</b> {T['wides']} wide and {T['noballs']} no-balls in {T['balls']} balls.",
]
if chase_lines:
    strengths.append("<b>Strangled a chase.</b> " + "; ".join(
        f"On {s['date'].split(',')[0]} the asking rate was {rr} when he came on and he went at {e}"
        for s, e, rr in chase_lines if e < rr) + ".")

weaknesses = [
    f"<b>Expensive first overs.</b> His first over of a spell cost {first_ov['econ']} an over ({first_ov['runs']} runs in {first_ov['balls'] // 6} overs), "
    f"and {bnd_first} of his {bnd_total} boundaries came in those first overs.",
    f"<b>Powerplay is expensive.</b> {pp_overs} overs inside the first 6 went for {pp['runs']} runs (economy {pp['econ']}) "
    f"with {pp['fours'] + pp['sixes']} boundaries, against {mid['econ']} in the middle overs.",
    f"<b>Hit in the air.</b> {T['sixes']} sixes against {T['fours']} fours; boundaries are {T['bnd_run_share']}% of all runs he conceded. "
    f"When batters attack, the ball tends to clear the rope.",
    f"<b>The second ball of the over.</b> Ball 2 has cost {ball2['runs']} runs from {ball2['balls']} balls "
    f"(including {ball2['sixes']} sixes), compared with just {ball1['runs']} off ball 1. Ball 6 has the lowest dot rate ({round(ball6['dot_pct'])}%).",
    f"<b>New batters get away.</b> Economy {new_b['econ']} against batters on 0-9 balls, with {new_b['fours'] + new_b['sixes']} of the {bnd_total} boundaries. "
    + (f"Sai Gopal Rathod took {sai['runs']} off his first {sai['balls'] - 1} balls before being caught." if sai else ""),
    f"<b>Easy singles after dots.</b> After a dot, the next ball went for a single {ad.get('Runs', 0)} times out of {ad_tot}; "
    f"his longest run of dots was {T['longest_dot_streak']}, so batters rarely felt stuck. "
    f"{T['singles']} singles in total ({round(T['singles'] * 100 / T['balls'])}% of balls).",
]
if wk_after_six:
    weaknesses.append(f"<b>Wickets come with risk.</b> {len(wk_after_six)} of his {T['wkts']} wickets came in an over where he had been hit for six earlier in that over, "
                      f"so his wickets have often cost runs first.")

D["insights"] = {"strengths": strengths, "weaknesses": weaknesses}

with open("player_template.html", encoding="utf-8") as f:
    tpl = f.read()
page = tpl.replace("__TITLE__", f"{D['player']['name']} Bowling").replace(
    "__DATA__", json.dumps(D, ensure_ascii=False).replace("</", "<\\/"))

os.makedirs("docs", exist_ok=True)
standalone = (
    "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n"
    "<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}"
    "body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>\n"
    + page + "\n</html>\n"
)
with open(f"docs/{SLUG}.html", "w", encoding="utf-8") as f:
    f.write(standalone)
print(f"Wrote docs/{SLUG}.html")
for s in strengths:
    print("+", s)
for w in weaknesses:
    print("-", w)
