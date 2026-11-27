"""Download and cache the ball-by-ball data for every played match (player_data/raw/<match id>.json)."""
import csv
import json
import os
import re

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

import extract_test20_stats as x

RAW_DIR = os.path.join("player_data", "raw")


def played_match_ids(results_csv="test20_match_results.csv", innings_csv="test20_innings_scores.csv"):
    with open(innings_csv, encoding="utf-8") as f:
        played = {r["Match ID"] for r in csv.DictReader(f)}
    with open(results_csv, encoding="utf-8") as f:
        return [r["Match ID"] for r in csv.DictReader(f) if r["Match ID"] in played]


def _parse(html):
    data = x.rsc_payload(html)
    innings = next(x.json_after(data, "innings"), [])
    profiles = next(x.json_after(data, "playerProfiles", "{"), {})
    # keep only what the analysis needs (profiles also hold phone numbers)
    slim = {u: {"name": x.full_name(v.get("name")), "gender": v.get("gender"),
                "bat": ((v.get("cricketSkills") or {}).get("batting") or {}).get("skills", []),
                "bowl": ((v.get("cricketSkills") or {}).get("bowling") or {}).get("skills", [])}
            for u, v in profiles.items()}
    genders = dict(re.findall(r'"playername":"([^"]+)"[^{}]*?"gender":"(male|female)"', data))
    return {"innings": innings, "profiles": slim, "names": x.build_name_map(data), "genders": genders}


def load_matches(match_ids, refresh=False, attempts=3):
    """Return {match_id: data}; downloads only matches not cached yet (or all, with refresh=True)."""
    os.makedirs(RAW_DIR, exist_ok=True)
    out, todo = {}, []
    for mid in match_ids:
        path = os.path.join(RAW_DIR, f"{mid}.json")
        if os.path.exists(path) and not refresh:
            with open(path, encoding="utf-8") as f:
                out[mid] = json.load(f)
        else:
            todo.append(mid)
    if todo:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            for mid in todo:
                for attempt in range(1, attempts + 1):
                    try:
                        page.goto(f"{x.BASE_URL}match/{mid}", wait_until="domcontentloaded", timeout=90000)
                        page.wait_for_timeout(1500)
                        parsed = _parse(page.content())
                        if parsed["innings"]:
                            break
                    except PlaywrightTimeout:
                        if attempt == attempts:
                            raise
                    page.wait_for_timeout(3000)
                out[mid] = parsed
                with open(os.path.join(RAW_DIR, f"{mid}.json"), "w", encoding="utf-8") as f:
                    json.dump(parsed, f)
                print(f"  downloaded match {mid}: {len(parsed['innings'])} innings")
            browser.close()
    return out
