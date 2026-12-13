# import json, datetime as dt
# from pathlib import Path

# F = Path("sent.json")

# def _load():
#     return json.loads(F.read_text()) if F.exists() else {}

# def sent_urls():
#     return set(_load())

# def sent_today():
#     today = dt.date.today().isoformat()
#     return sum(1 for d in _load().values() if d == today)

# def mark(url):
#     d = _load()
#     d[url] = dt.date.today().isoformat()
#     F.write_text(json.dumps(d, indent=2))


import json, datetime as dt
from pathlib import Path

F = Path("sent.json")

def norm(url):
    return url.split("?")[0].rstrip("/").lower()

def _load():
    if not F.exists():
        return {}
    try:
        d = json.loads(F.read_text())
    except json.JSONDecodeError:
        return {}
    return {k: (v if isinstance(v, dict) else {"date": v, "name": "", "company": ""})
            for k, v in d.items()}

def sent_urls():
    return set(_load())

def sent_companies():
    return {v["company"].lower() for v in _load().values() if v.get("company")}

def sent_today():
    today = dt.date.today().isoformat()
    return sum(1 for v in _load().values() if v["date"] == today)

def mark(url, name="", company=""):
    d = _load()
    d[norm(url)] = {"date": dt.date.today().isoformat(),
                    "name": name, "company": company}
    F.write_text(json.dumps(d, indent=2))