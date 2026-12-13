# LinkedIn Cold DM Automation

Automated LinkedIn outreach tool for scraping 1st-degree founder connections and sending personalized cold DMs with built-in duplicate/conversation checks, page-level scrape caching, and a local web dashboard.

## Features

- **Accurate Profile Scraping**: Extracts each person's primary profile link, name, headline, position, company, location, and summary snippet per search card without mixing mutual-connection URLs.
- **Page & URL Caching**: Tracks previously scraped search pages in `data/scrape_cache.json` so re-runs skip already-scraped pages unless `--next` or `--force` is used.
- **Already-Messaged Protection**: Checks both local history (`data/sent.json`, `data/skipped.json`) and live LinkedIn chat history before typing or sending—never messages someone you already contacted.
- **Profile & Chat Verification**: Closes stale chat overlays and verifies the loaded profile name and chat header match the target before sending.
- **Automated Outreach UI**: One-click **Auto Send All** (with live progress, stop control, randomized delays, and daily limit enforcement) or per-person **Auto Send** / **Prefill Only** / **Skip**.
- **Auto-Initialized `data/` Folder**: All separate data files and `data/message.txt` are created automatically when running the scripts.

## Project Structure

```text
.
├── main.py              # FastAPI server & automated batch sender
├── scrape.py            # LinkedIn 1st-degree founder scraper with page cache
├── browser.py           # Playwright browser automation & conversation checker
├── loader.py            # Target loader & cold DM template renderer
├── state.py             # Storage manager for data/ JSON & template files
├── static/index.html    # Local web dashboard (http://127.0.0.1:8000)
├── requirements.txt     # Python dependencies
└── data/                # Auto-created runtime data directory (gitignored)
    ├── targets.json     # Scraped founder profiles
    ├── sent.json        # Sent DM log (with timestamps)
    ├── skipped.json     # Skipped profiles (e.g. already messaged on LinkedIn)
    ├── scrape_cache.json# Completed search pages & seen URLs cache
    ├── message.txt      # Cold DM message template
    └── debug.png        # Screenshot captured on automation error
```

## Setup

### 1. Create and activate a virtual environment
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies & Playwright browser
```bash
pip install -r requirements.txt
playwright install
```

## Usage

### Step 1: Scrape 1st-degree founders
```bash
python scrape.py
```
- On the first run, Chromium opens so you can log in to LinkedIn (your session is persisted in `./li-profile`).
- Subsequent runs reuse the session and skip pages already cached in `data/scrape_cache.json`.

Optional flags:
```bash
# Scrape the next 5 uncached pages after your last run
python scrape.py --next

# Search a custom keyword across 3 pages
python scrape.py --keyword "co-founder" --pages 3

# Force re-scrape even if pages are cached
python scrape.py --force
```

### Step 2: Run the outreach dashboard
```bash
uvicorn main:app
```
Open **`http://127.0.0.1:8000`** in your browser:
1. Edit your cold DM template in **Cold DM Template (`data/message.txt`)** or directly in the file.
   - Supported placeholders: `{first_name}`, `{last_name}`, `{full_name}`, `{company}`, `{position}`, `{headline}`, `{location}`.
2. Click **Auto Send All (up to daily limit)** to automatically open each pending founder's profile, verify no prior messages exist on LinkedIn, send the personalized DM, and mark them sent—or click **Auto Send** / **Prefill Only** / **Skip** on individual cards.

## Configuration

In `main.py`:
- `DAILY_LIMIT = 15`: Maximum DMs allowed per day.
- `SKIP_SAME_COMPANY = False`: Set to `True` to avoid messaging multiple founders at the same company.
