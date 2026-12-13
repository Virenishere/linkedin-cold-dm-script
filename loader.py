import json
from pathlib import Path
import state


def get_field(row: dict, *keys: str, default: str = "") -> str:
    for key in keys:
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return default


def load_connections(path: Path | str | None = None) -> list[dict]:
    state.ensure_data_files()
    p = Path(path) if path else state.TARGETS_FILE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_connections(rows: list[dict], path: Path | str | None = None) -> None:
    state.ensure_data_files()
    p = Path(path) if path else state.TARGETS_FILE
    p.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")


def get_message_template(template_path: Path | str | None = None) -> str:
    state.ensure_data_files()
    if template_path:
        p = Path(template_path)
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(state.DEFAULT_MESSAGE_TEMPLATE, encoding="utf-8")
        return p.read_text(encoding="utf-8")
    return state.MESSAGE_FILE.read_text(encoding="utf-8")


def save_message_template(text: str, template_path: Path | str | None = None) -> None:
    state.ensure_data_files()
    p = Path(template_path) if template_path else state.MESSAGE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def render(row: dict, template_path: Path | str | None = None) -> str:
    template = get_message_template(template_path)
    first_name = get_field(row, "first_name", "First Name", default="there")
    full_name = get_field(row, "full_name", "Full Name", default=first_name)
    last_name = get_field(row, "last_name", "Last Name", default="")
    company = get_field(row, "company", "Company", default="your company")
    position = get_field(row, "position", "Position", "headline", default="Founder")
    headline = get_field(row, "headline", "Position", "position", default=position)
    location = get_field(row, "location", "Location", default="")

    return (
        template.replace("{first_name}", first_name)
        .replace("{last_name}", last_name)
        .replace("{full_name}", full_name)
        .replace("{company}", company)
        .replace("{position}", position)
        .replace("{headline}", headline)
        .replace("{location}", location)
    )
