import json
from pathlib import Path

def load_connections(path="data/targets.json"):
    p = Path(path)
    if not p.exists():
        print(f"[loader] {path} not found - run `python scrape.py` first")
        return []
    return json.loads(p.read_text(encoding="utf-8"))

def render(row, template_path="message.txt"):
    t = Path(template_path).read_text(encoding="utf-8")
    return (t.replace("{first_name}", row["First Name"])
             .replace("{company}", row.get("Company") or "your company"))