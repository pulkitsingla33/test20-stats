"""Build test20_stats_page.html (sortable stats web page) from the CSVs made by extract_test20_stats.py."""
import csv
import json
from datetime import date, datetime


def load(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def team_name(t):
    return {"South asia": "South Asia"}.get(t, t)


def overs_to_balls(o):
    w, _, p = o.partition(".")
    return int(w) * 6 + int(p or 0)


bat = load("test20_batting_stats.csv")
bowl = load("test20_bowling_stats.csv")
fld = load("test20_fielding_stats.csv")
teams = load("test20_team_stats.csv")
matches = load("test20_match_results.csv")
inns = load("test20_innings_scores.csv")

from players import PLAYERS  # noqa: E402

page_of = {p["username"]: p["slug"] for p in PLAYERS}
for rows in (bat, bowl, fld):
    for r in rows:
        r["Team"] = team_name(r["Team"])
        if r.get("Username") in page_of:
            r["_page"] = page_of[r["Username"]]
        r.pop("Username", None)
        r.pop("Gender", None)

# cards for the player analytics section, from player_data/<slug>.json
player_cards = []
for p in PLAYERS:
    try:
        with open(f"player_data/{p['slug']}.json", encoding="utf-8") as f:
            pd = json.load(f)
    except FileNotFoundError:
        continue
    t, h = pd["totals"], pd["player"]
    if p["role"] == "bowling":
        headline, sub = f"{t['wkts']}/{t['runs']}", f"{t['overs']} ov · econ {t['econ']}"
        style = h.get("bowling_style", "")
    else:
        headline, sub = f"{t['runs']} runs", f"{t['innings']} inns · SR {t['sr']}"
        style = h.get("batting_style", "")
    player_cards.append({"slug": p["slug"], "name": p.get("name") or h["name"], "team": h["team"], "role": p["role"],
                         "style": style, "headline": headline, "sub": sub})
for r in bowl:
    r["Balls"] = overs_to_balls(r["Overs"])
    r["Dot%"] = round(int(r["Dots"]) * 100 / r["Balls"], 1) if r["Balls"] else 0

team_rows = []
for t in teams:
    rf, ra = int(t["runs_for"]), int(t["runs_against"])
    team_rows.append({"Team": team_name(t["Team"]), "P": t["P"], "W": t["W"], "L": t["L"], "D": t["D"], "NR": t["NR"],
                      "Runs For": rf, "Runs Against": ra, "Net Runs": f"{rf - ra:+d}"})

match_rows = []
for m in matches:
    dt = datetime.strptime(m["Date"], "%b %d, %Y, %I:%M %p")
    res = m["Result"].rstrip("!")
    outcome = "nr" if "Abandon" in res else "draw" if "Draw" in res else "win"
    scores = [f"{team_name(i['Batting Team'])} {i['Score']} ({i['Overs']})" for i in inns if i["Match ID"] == m["Match ID"]]
    match_rows.append({"Date": dt.strftime("%a %d %b"), "SortDate": dt.isoformat(),
                       "Match": f"{team_name(m['Team A'])} v {team_name(m['Team B'])}",
                       "Type": m["Type"].title(), "Result": res, "Outcome": outcome,
                       "Innings": " · ".join(scores) or "No play"})

# leaders
top_bat = bat[0]
top_bowl = bowl[0]
hs = max(bat, key=lambda r: int(r["HS"].rstrip("*")))
best_bbi = max(bowl, key=lambda r: (int(r["BBI"].split("/")[0]), -int(r["BBI"].split("/")[1])))
dots = max(bowl, key=lambda r: int(r["Dots"]))
econ = min((r for r in bowl if r["Balls"] >= 36), key=lambda r: float(r["Econ"]))
sixes = max(bat, key=lambda r: int(r["6s"]))
team_hi = max(inns, key=lambda r: int(r["Score"].split("/")[0]))
leaders = [
    {"k": "Most runs", "v": top_bat["Runs"], "u": "runs", "n": top_bat["Player"], "t": f"{top_bat['Team']} · SR {top_bat['SR']}"},
    {"k": "Most wickets", "v": top_bowl["Wkts"], "u": "wkts", "n": top_bowl["Player"], "t": f"{top_bowl['Team']} · Econ {top_bowl['Econ']}"},
    {"k": "Highest score", "v": hs["HS"], "u": "", "n": hs["Player"], "t": hs["Team"]},
    {"k": "Best bowling", "v": best_bbi["BBI"], "u": "", "n": best_bbi["Player"], "t": best_bbi["Team"]},
    {"k": "Most dot balls", "v": dots["Dots"], "u": f"of {dots['Balls']}", "n": dots["Player"], "t": f"{dots['Team']} · {dots['Dot%']}% dots"},
    {"k": "Best economy (min 6 ov)", "v": econ["Econ"], "u": "rpo", "n": econ["Player"], "t": f"{econ['Team']} · {econ['Overs']} ov"},
    {"k": "Most sixes", "v": sixes["6s"], "u": "sixes", "n": sixes["Player"], "t": sixes["Team"]},
    {"k": "Highest team total", "v": team_hi["Score"], "u": "", "n": team_name(team_hi["Batting Team"]),
     "t": f"v {team_name(team_hi['Bowling Team'])}"},
]

meta = {
    "matches": len(matches), "innings": len(inns),
    "runs": sum(int(i["Score"].split("/")[0]) for i in inns),
    "wickets": sum(int(i["Score"].split("/")[1]) for i in inns),
    "fours": sum(int(r["4s"]) for r in bat), "sixes": sum(int(r["6s"]) for r in bat),
    "teams": sorted(t["Team"] for t in team_rows),
    "extracted": date.today().strftime("%d %b %Y"),
}

data = {"meta": meta, "leaders": leaders, "players": player_cards, "batting": bat, "bowling": bowl, "fielding": fld,
        "teams": team_rows, "matches": match_rows}
with open("page_template.html", encoding="utf-8") as f:
    html = f.read().replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
with open("test20_stats_page.html", "w", encoding="utf-8") as f:
    f.write(html)
print("Wrote test20_stats_page.html", len(html), "bytes")

# Standalone copy for GitHub Pages (served from the docs/ folder): needs a full document skeleton.
import os
os.makedirs("docs", exist_ok=True)
standalone = (
    "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n"
    "<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}"
    "body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>\n"
    + html + "\n</html>\n"
)
with open(os.path.join("docs", "index.html"), "w", encoding="utf-8") as f:
    f.write(standalone)
open(os.path.join("docs", ".nojekyll"), "w").close()
print("Wrote docs/index.html for GitHub Pages")
