import datetime as dt
import json
from pathlib import Path

DATA_DIR = Path("data")
TARGETS_FILE = DATA_DIR / "targets.json"
SENT_FILE = DATA_DIR / "sent.json"
SKIPPED_FILE = DATA_DIR / "skipped.json"
SCRAPE_CACHE_FILE = DATA_DIR / "scrape_cache.json"
MESSAGE_FILE = DATA_DIR / "message.txt"
DEBUG_SCREENSHOT = DATA_DIR / "debug.png"

LEGACY_SENT_FILE = Path("sent.json")
LEGACY_MESSAGE_FILE = Path("message.txt")

DEFAULT_MESSAGE_TEMPLATE = (
    "Hi {first_name},\n\n"
    "Saw you're building {company} ({position}) — really interesting work. "
    "Would love to connect and chat briefly!\n\n"
    "Best,"
)

DEFAULT_SCRAPE_CACHE = {
    "keywords": {},
    "seen_urls": {},
}


def norm(url: str) -> str:
    return (url or "").split("?")[0].rstrip("/").lower()


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        content = path.read_text(encoding="utf-8").strip()
        if not content:
            return default
        return json.loads(content)
    except (json.JSONDecodeError, OSError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def ensure_data_files() -> None:
    """Create the data directory and initialize separate data/cache/template files if missing."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not TARGETS_FILE.exists():
        _write_json(TARGETS_FILE, [])

    if not SENT_FILE.exists():
        if LEGACY_SENT_FILE.exists():
            legacy = _read_json(LEGACY_SENT_FILE, {})
            if isinstance(legacy, dict):
                migrated = {
                    norm(k): (
                        v
                        if isinstance(v, dict)
                        else {"date": str(v), "name": "", "company": "", "status": "sent"}
                    )
                    for k, v in legacy.items()
                }
                _write_json(SENT_FILE, migrated)
            else:
                _write_json(SENT_FILE, {})
        else:
            _write_json(SENT_FILE, {})

    if not SKIPPED_FILE.exists():
        _write_json(SKIPPED_FILE, {})

    if not SCRAPE_CACHE_FILE.exists():
        _write_json(SCRAPE_CACHE_FILE, DEFAULT_SCRAPE_CACHE)

    if not MESSAGE_FILE.exists():
        if LEGACY_MESSAGE_FILE.exists():
            text = LEGACY_MESSAGE_FILE.read_text(encoding="utf-8")
            MESSAGE_FILE.write_text(text or DEFAULT_MESSAGE_TEMPLATE, encoding="utf-8")
        else:
            MESSAGE_FILE.write_text(DEFAULT_MESSAGE_TEMPLATE, encoding="utf-8")


def _load_sent() -> dict:
    ensure_data_files()
    raw = _read_json(SENT_FILE, {})
    if not isinstance(raw, dict):
        return {}
    return {
        norm(k): (
            v
            if isinstance(v, dict)
            else {"date": str(v), "name": "", "company": "", "status": "sent"}
        )
        for k, v in raw.items()
    }


def _load_skipped() -> dict:
    ensure_data_files()
    raw = _read_json(SKIPPED_FILE, {})
    return {norm(k): v for k, v in raw.items()} if isinstance(raw, dict) else {}


def sent_urls() -> set[str]:
    return set(_load_sent().keys())


def skipped_urls() -> set[str]:
    return set(_load_skipped().keys())


def is_sent(url: str) -> bool:
    return norm(url) in _load_sent()


def is_skipped(url: str) -> bool:
    return norm(url) in _load_skipped()


def is_handled(url: str) -> bool:
    key = norm(url)
    return key in _load_sent() or key in _load_skipped()


def sent_companies() -> set[str]:
    return {
        v["company"].strip().lower()
        for v in _load_sent().values()
        if isinstance(v, dict) and v.get("company")
    }


def sent_today() -> int:
    today = dt.date.today().isoformat()
    return sum(
        1
        for v in _load_sent().values()
        if isinstance(v, dict) and v.get("date") == today
    )


def sent_count() -> int:
    return len(_load_sent())


def skipped_count() -> int:
    return len(_load_skipped())


def mark(url: str, name: str = "", company: str = "", status: str = "sent") -> None:
    d = _load_sent()
    now = dt.datetime.now()
    d[norm(url)] = {
        "date": now.date().isoformat(),
        "sent_at": now.isoformat(timespec="seconds"),
        "name": name,
        "company": company,
        "status": status,
    }
    _write_json(SENT_FILE, d)


def mark_skipped(
    url: str,
    name: str = "",
    company: str = "",
    reason: str = "already_messaged_on_linkedin",
) -> None:
    d = _load_skipped()
    now = dt.datetime.now()
    d[norm(url)] = {
        "date": now.date().isoformat(),
        "skipped_at": now.isoformat(timespec="seconds"),
        "name": name,
        "company": company,
        "reason": reason,
    }
    _write_json(SKIPPED_FILE, d)


def load_scrape_cache() -> dict:
    ensure_data_files()
    cache = _read_json(SCRAPE_CACHE_FILE, {})
    if not isinstance(cache, dict):
        cache = {}
    cache.setdefault("keywords", {})
    cache.setdefault("seen_urls", {})
    return cache


def save_scrape_cache(cache: dict) -> None:
    ensure_data_files()
    _write_json(SCRAPE_CACHE_FILE, cache)


def get_pages_done(keyword: str) -> list[int]:
    cache = load_scrape_cache()
    kw_entry = cache.get("keywords", {}).get(keyword.lower(), {})
    pages = kw_entry.get("pages_done", [])
    return sorted({int(p) for p in pages})


def record_scraped_page(
    keyword: str,
    page_num: int,
    urls: list[str],
    total_cards: int,
    founders_saved: int,
) -> None:
    cache = load_scrape_cache()
    kw_key = keyword.lower()
    now = dt.datetime.now().isoformat(timespec="seconds")

    kw_entry = cache["keywords"].setdefault(
        kw_key,
        {"pages_done": [], "last_page": 0, "page_results": {}, "updated_at": now},
    )
    pages_done = set(kw_entry.get("pages_done", []))
    pages_done.add(page_num)
    kw_entry["pages_done"] = sorted(pages_done)
    kw_entry["last_page"] = max(int(kw_entry.get("last_page", 0)), page_num)
    kw_entry["updated_at"] = now
    kw_entry.setdefault("page_results", {})[str(page_num)] = {
        "scraped_at": now,
        "total_cards": total_cards,
        "founders_saved": founders_saved,
        "urls": [norm(u) for u in urls],
    }

    seen = cache.setdefault("seen_urls", {})
    for u in urls:
        nu = norm(u)
        if nu not in seen:
            seen[nu] = {"first_seen": now, "keyword": kw_key, "page": page_num}

    save_scrape_cache(cache)
