# TestTwenty 2026 Stats

Tournament stats for the Youth TestTwenty Championship 2026, scraped from the scorecards on test20.gullyball.com.

The website is in `docs/index.html` and is published with GitHub Pages.

## Update the stats

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --only-binary=:all: -r requirements.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python extract_test20_stats.py   # writes the CSV files
python build_stats_page.py                     # rebuilds docs/index.html
git add -A
git commit -m "Update stats"
git push
```

`--only-binary=:all:` is needed on Python 3.9, where the newest `greenlet` has no prebuilt Windows wheel.
