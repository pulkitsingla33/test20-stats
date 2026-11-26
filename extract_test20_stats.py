"""
Extract full tournament stats for the Test Twenty tournament on test20.gullyball.com.

The site is a Next.js app: match cards are not <a> links and scorecard tables show
truncated player names. Instead of scraping the DOM, this script reads the structured
JSON that each page embeds in its React Server Components payload (self.__next_f):

  * Home page  -> "matchesInfo": list of matches (id, teams, tournament, date, type)
  * /match/<id> -> "innings": per-innings batsManDetail / bowlerDetail / overDetail,
                   plus user profiles that map usernames to full player names.

Outputs (in the current directory):
  test20_batting_stats.csv, test20_bowling_stats.csv, test20_fielding_stats.csv,
  test20_team_stats.csv, test20_match_results.csv, test20_innings_scores.csv
"""
import csv
import json
import re
from collections import defaultdict

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

BASE_URL = "https://test20.gullyball.com/"
TOURNAMENT_KEYWORD = "testtwenty"  # matched against the tournament name (case-insensitive)

_decoder = json.JSONDecoder()


# ---------------------------------------------------------------- helpers
def to_int(val, default: int = 0) -> int:
    val = re.sub(r"[^\d-]", "", str(val if val is not None else "").strip())
    return int(val) if val not in ("", "-") else default


def balls_to_overs(balls: int) -> str:
    return f"{balls // 6}.{balls % 6}"


def rsc_payload(html: str) -> str:
    """Concatenate the Next.js RSC flight data embedded in the page."""
    out = []
    for chunk in re.findall(r"self\.__next_f\.push\((\[.*?\])\)</script>", html, re.S):
        try:
            arr = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        if len(arr) > 1 and isinstance(arr[1], str):
            out.append(arr[1])
    return "".join(out)


def json_after(data: str, key: str, opener: str = "["):
    """Yield every JSON value that follows `"key":` in the payload."""
    for m in re.finditer(r'"%s":\%s' % (re.escape(key), opener), data):
        try:
            val, _ = _decoder.raw_decode(data, m.end() - 1)
            yield val
        except json.JSONDecodeError:
            continue


def full_name(name_obj) -> str:
    if not isinstance(name_obj, dict):
        return ""
    return " ".join(p for p in (name_obj.get("firstName"), name_obj.get("lastName")) if p).strip()


def build_name_map(data: str) -> dict:
    """username -> 'First Last' from every profile structure the page embeds."""
    names = {}
    patterns = [
        r'"userName":"([^"]+)","profile":\{"name":(\{[^}]*\})',
        r'"name":"([^"]+)","profileName":(\{[^}]*\})',
        r'"([a-z0-9]+)":\{"_id":"[0-9a-f]+","name":(\{[^}]*\})',
    ]
    for pat in patterns:
        for user, obj in re.findall(pat, data):
            try:
                n = full_name(json.loads(obj))
            except json.JSONDecodeError:
                continue
            if n:
                names.setdefault(user, n)
    for user, n in re.findall(r'"playerName":"([^"]+)"[^{}]*?"playerProfileName":"([^"]+)"', data):
        names.setdefault(user, n)
    return names


# ---------------------------------------------------------------- scraping
def collect_matches(page) -> list:
    page.goto(BASE_URL, wait_until="networkidle", timeout=60000)
    data = rsc_payload(page.content())
    matches = {}
    for info_list in json_after(data, "matchesInfo"):
        for m in info_list:
            tname = ((m.get("tournamentId") or {}).get("name") or "")
            if TOURNAMENT_KEYWORD not in tname.lower().replace(" ", ""):
                continue
            matches[m["matchId"]] = {
                "match_id": m["matchId"],
                "tournament": tname,
                "team_a": (m.get("teamA") or {}).get("name", ""),
                "team_b": (m.get("teamB") or {}).get("name", ""),
                "date": m.get("localDate", ""),
                "match_type": m.get("matchType", ""),
                "venue": (m.get("venue") or {}).get("name", ""),
            }
    return sorted(matches.values(), key=lambda x: x["match_id"])


def scrape_match(page, match_id: str, attempts: int = 3):
    # The scorecard JSON is server-rendered, so "load" is enough; "networkidle" can
    # time out because of continuous analytics traffic on the page.
    innings, data = [], ""
    for attempt in range(1, attempts + 1):
        try:
            page.goto(f"{BASE_URL}match/{match_id}", wait_until="load", timeout=90000)
            data = rsc_payload(page.content())
            innings = next(json_after(data, "innings"), [])
            if innings:
                break
        except PlaywrightTimeout:
            if attempt == attempts:
                raise
        page.wait_for_timeout(2000)
    result = ""
    m = re.search(r'"matchResult":"([^"]*)"', data)
    if m:
        result = m.group(1)
    return innings, build_name_map(data), result


# ---------------------------------------------------------------- aggregation
def new_bat():
    return {"matches": set(), "innings": 0, "not_outs": 0, "runs": 0, "balls": 0, "fours": 0,
            "sixes": 0, "thirties": 0, "fifties": 0, "hundreds": 0, "ducks": 0,
            "high_score": -1, "high_score_no": False}


def new_bowl():
    return {"matches": set(), "innings": 0, "balls": 0, "maidens": 0, "runs": 0, "wickets": 0,
            "dots": 0, "nb": 0, "wd": 0, "best_w": -1, "best_r": 9999, "three_w": 0, "five_w": 0}


def scrape_tournament():
    batting = defaultdict(new_bat)
    bowling = defaultdict(new_bowl)
    fielding = defaultdict(lambda: {"catches": 0, "run_outs": 0})
    player_info = {}  # username -> (name, team, gender)
    results, innings_rows = [], []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})

        matches = collect_matches(page)
        print(f"Found {len(matches)} matches.")

        for match in matches:
            mid = match["match_id"]
            print(f"Scraping match {mid}: {match['team_a']} vs {match['team_b']} ({match['date']})")
            try:
                innings, names, result = scrape_match(page, mid)
            except PlaywrightTimeout:
                print("  Timed out, skipping.")
                continue
            match["result"] = result
            teams = {match["team_a"], match["team_b"]}

            played = [i for i in innings if to_int(i.get("inningRun")) or to_int(i.get("inningWkt"))
                      or any(to_int(b.get("bowlerBall")) for b in i.get("bowlerDetail", []))]
            print(f"  {len(played)} innings with play. Result: {result or '-'}")

            for inn in played:
                bat_team = inn.get("battingTeam", "")
                bowl_team = next((t for t in teams if t != bat_team), "")
                legal_balls = sum(to_int(b.get("bowlerBall")) for b in inn.get("bowlerDetail", []))
                innings_rows.append({
                    "Match ID": mid, "Date": match["date"], "Inning": inn.get("inningId"),
                    "Batting Team": bat_team, "Bowling Team": bowl_team,
                    "Score": f"{to_int(inn.get('inningRun'))}/{to_int(inn.get('inningWkt'))}",
                    "Overs": balls_to_overs(legal_balls), "Extras": to_int(inn.get("inningExtraRuns")),
                })

                # dot balls from ball-by-ball data
                dots = defaultdict(int)
                for over in inn.get("overDetail", []):
                    for ball in over.get("balls", []):
                        if ball.get("wide_noBall"):
                            continue
                        if to_int(ball.get("ballrun")) == 0 or ball.get("isBye") or ball.get("isLegBye"):
                            dots[ball.get("bowler")] += 1

                for b in inn.get("batsManDetail", []):
                    user = b.get("batsmanName")
                    if not user or to_int(b.get("batOrderId")) == 0:
                        continue  # did not bat
                    player_info[user] = (names.get(user, user), bat_team, b.get("gender", ""))
                    runs, balls = to_int(b.get("batsmanRun")), to_int(b.get("batsmanBall"))
                    out_tag = (b.get("batsmanOutTag") or "").strip()
                    # empty tag = not out; "retired"/"retiredHurt" also count as not out (retiredOut doesn't)
                    not_out = out_tag == "" or out_tag.lower() in ("retired", "retiredhurt", "retired hurt")
                    rec = batting[user]
                    rec["matches"].add(mid)
                    rec["innings"] += 1
                    rec["not_outs"] += int(not_out)
                    rec["runs"] += runs
                    rec["balls"] += balls
                    rec["fours"] += to_int(b.get("batsmanFour"))
                    rec["sixes"] += to_int(b.get("batsmanSix"))
                    if runs >= 100:
                        rec["hundreds"] += 1
                    elif runs >= 50:
                        rec["fifties"] += 1
                    elif runs >= 30:
                        rec["thirties"] += 1
                    if runs == 0 and not not_out:
                        rec["ducks"] += 1
                    if runs > rec["high_score"] or (runs == rec["high_score"] and not_out):
                        rec["high_score"], rec["high_score_no"] = runs, not_out

                    fielder = b.get("catchTaken")
                    if out_tag.lower() == "catch" and fielder and fielder != "null":
                        fielding[fielder]["catches"] += 1
                    thrower = b.get("runOutThrow")
                    if out_tag.lower() == "runout" and thrower and thrower != "null":
                        fielding[thrower]["run_outs"] += 1
                    for f in (fielder, thrower):
                        if f and f != "null" and f not in player_info:
                            player_info[f] = (names.get(f, f), bowl_team, "")

                for b in inn.get("bowlerDetail", []):
                    user = b.get("bowlerName")
                    balls = to_int(b.get("bowlerBall"))
                    if not user or balls == 0:
                        continue  # did not bowl
                    player_info.setdefault(user, (names.get(user, user), bowl_team, b.get("gender", "")))
                    runs, wkts = to_int(b.get("bowlerRun")), to_int(b.get("bowlerWkt"))
                    rec = bowling[user]
                    rec["matches"].add(mid)
                    rec["innings"] += 1
                    rec["balls"] += balls
                    rec["runs"] += runs
                    rec["wickets"] += wkts
                    rec["maidens"] += to_int(b.get("maiden"))
                    rec["wd"] += to_int(b.get("wideBall"))
                    rec["nb"] += to_int(b.get("noBall"))
                    rec["dots"] += dots.get(user, 0)
                    rec["three_w"] += int(wkts >= 3)
                    rec["five_w"] += int(wkts >= 5)
                    if wkts > rec["best_w"] or (wkts == rec["best_w"] and runs < rec["best_r"]):
                        rec["best_w"], rec["best_r"] = wkts, runs

            results.append(match)

        browser.close()

    return batting, bowling, fielding, player_info, results, innings_rows


# ---------------------------------------------------------------- export
def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)


def export_stats(batting, bowling, fielding, player_info, results, innings_rows):
    def who(u):
        return player_info.get(u, (u, "", ""))

    bat_rows = []
    for u, r in batting.items():
        name, team, gender = who(u)
        outs = r["innings"] - r["not_outs"]
        bat_rows.append({
            "Player": name, "Team": team, "Gender": gender, "Mat": len(r["matches"]),
            "Inns": r["innings"], "NO": r["not_outs"], "Runs": r["runs"],
            "HS": f"{r['high_score']}*" if r["high_score_no"] else str(r["high_score"]),
            "Avg": round(r["runs"] / outs, 2) if outs else "-", "BF": r["balls"],
            "SR": round(r["runs"] * 100 / r["balls"], 2) if r["balls"] else 0.0,
            "30s": r["thirties"], "50s": r["fifties"], "100s": r["hundreds"], "Ducks": r["ducks"],
            "4s": r["fours"], "6s": r["sixes"], "Username": u,
        })
    bat_rows.sort(key=lambda x: (-x["Runs"], -x["SR"]))
    write_csv("test20_batting_stats.csv", bat_rows)

    bowl_rows = []
    for u, r in bowling.items():
        name, team, gender = who(u)
        bowl_rows.append({
            "Player": name, "Team": team, "Gender": gender, "Mat": len(r["matches"]),
            "Inns": r["innings"], "Overs": balls_to_overs(r["balls"]), "Mdns": r["maidens"],
            "Runs": r["runs"], "Wkts": r["wickets"],
            "BBI": f"{r['best_w']}/{r['best_r']}" if r["best_w"] >= 0 else "-",
            "Avg": round(r["runs"] / r["wickets"], 2) if r["wickets"] else "-",
            "Econ": round(r["runs"] * 6 / r["balls"], 2) if r["balls"] else 0.0,
            "SR": round(r["balls"] / r["wickets"], 2) if r["wickets"] else "-",
            "Dots": r["dots"], "WD": r["wd"], "NB": r["nb"], "3W+": r["three_w"], "5W+": r["five_w"],
            "Username": u,
        })
    bowl_rows.sort(key=lambda x: (-x["Wkts"], x["Econ"]))
    write_csv("test20_bowling_stats.csv", bowl_rows)

    field_rows = []
    for u, r in fielding.items():
        name, team, _ = who(u)
        field_rows.append({"Player": name, "Team": team, "Catches": r["catches"],
                           "Run Outs": r["run_outs"], "Total": r["catches"] + r["run_outs"], "Username": u})
    field_rows.sort(key=lambda x: (-x["Total"], -x["Catches"]))
    write_csv("test20_fielding_stats.csv", field_rows)

    write_csv("test20_innings_scores.csv", innings_rows)
    write_csv("test20_match_results.csv", [{
        "Match ID": m["match_id"], "Date": m["date"], "Type": m["match_type"], "Venue": m["venue"],
        "Team A": m["team_a"], "Team B": m["team_b"], "Result": m.get("result", ""),
    } for m in results])

    # team table
    teams = defaultdict(lambda: {"P": 0, "W": 0, "L": 0, "D": 0, "NR": 0, "runs_for": 0, "runs_against": 0})
    for m in results:
        res = (m.get("result") or "").lower()
        for t in (m["team_a"], m["team_b"]):
            rec = teams[t]
            rec["P"] += 1
            if "abandon" in res or "no result" in res or not res:
                rec["NR"] += 1
            elif "draw" in res or "tie" in res:
                rec["D"] += 1
            elif res.startswith(t.lower()):
                rec["W"] += 1
            else:
                rec["L"] += 1
    for row in innings_rows:
        runs = to_int(row["Score"].split("/")[0])
        teams[row["Batting Team"]]["runs_for"] += runs
        teams[row["Bowling Team"]]["runs_against"] += runs
    team_rows = [{"Team": t, **v} for t, v in teams.items()]
    team_rows.sort(key=lambda x: (-x["W"], x["L"]))
    write_csv("test20_team_stats.csv", team_rows)

    print("\nTop 10 Run Scorers:")
    for r in bat_rows[:10]:
        print(f"  {r['Player']} ({r['Team']}): {r['Runs']} runs ({r['Inns']} inns, Avg {r['Avg']}, SR {r['SR']}, HS {r['HS']})")
    print("\nTop 10 Wicket Takers:")
    for r in bowl_rows[:10]:
        print(f"  {r['Player']} ({r['Team']}): {r['Wkts']} wkts ({r['Overs']} ov, Econ {r['Econ']}, BBI {r['BBI']})")
    print("\nSaved test20_batting_stats.csv, test20_bowling_stats.csv, test20_fielding_stats.csv,")
    print("      test20_team_stats.csv, test20_match_results.csv, test20_innings_scores.csv")


if __name__ == "__main__":
    export_stats(*scrape_tournament())
