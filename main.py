import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import random
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import loader
import state
from browser import Browser

DAILY_LIMIT = 15
SKIP_SAME_COMPANY = False  # True = also skip other founders at a company you've messaged

browser = Browser()
browser_lock = asyncio.Lock()

auto_task: asyncio.Task | None = None
auto_status = {
    "running": False,
    "stop_requested": False,
    "current": "",
    "sent": 0,
    "skipped": 0,
    "errors": [],
    "message": "Idle",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.ensure_data_files()
    await browser.start()
    yield
    if auto_task and not auto_task.done():
        auto_task.cancel()
    await browser.stop()


app = FastAPI(lifespan=lifespan)


class UrlIn(BaseModel):
    url: str


class TemplateIn(BaseModel):
    template: str


def _row_url(row: dict) -> str:
    return state.norm(loader.get_field(row, "url", "URL"))


def pending() -> dict[str, dict]:
    state.ensure_data_files()
    done = state.sent_urls()
    skipped = state.skipped_urls()
    cos = state.sent_companies() if SKIP_SAME_COMPANY else set()
    out = {}
    for row in loader.load_connections():
        url = _row_url(row)
        if not url or url in done or url in skipped:
            continue
        company = loader.get_field(row, "company", "Company")
        if company and company.lower() in cos:
            continue
        out[url] = row
    return out


async def _process_single_target(url: str, row: dict, auto_send: bool) -> dict:
    name = loader.get_field(row, "full_name", "first_name", "First Name")
    company = loader.get_field(row, "company", "Company")
    message = loader.render(row)

    async with browser_lock:
        result = await browser.send_dm(
            url, message, expected_name=name, auto_send=auto_send
        )

    status = result.get("status")
    if status == "already_messaged":
        state.mark_skipped(
            url,
            name=name,
            company=company,
            reason=f"already_messaged_on_linkedin ({result.get('existing_messages', 1)} msgs)",
        )
    elif status == "sent":
        state.mark(url, name=name, company=company, status="sent")

    return result


@app.get("/", response_class=HTMLResponse)
def index():
    return Path("static/index.html").read_text(encoding="utf-8")


@app.get("/targets")
def targets():
    rows = pending()
    items = []
    for url, row in rows.items():
        items.append(
            {
                "url": url,
                "name": loader.get_field(row, "full_name", "first_name", "First Name"),
                "first_name": loader.get_field(row, "first_name", "First Name"),
                "company": loader.get_field(row, "company", "Company"),
                "position": loader.get_field(row, "position", "Position", "headline"),
                "headline": loader.get_field(row, "headline", "Position", "position"),
                "location": loader.get_field(row, "location", "Location"),
                "summary": loader.get_field(row, "summary_snippet"),
                "message": loader.render(row),
            }
        )
    return {
        "targets": items,
        "stats": {
            "pending": len(items),
            "sent_today": state.sent_today(),
            "daily_limit": DAILY_LIMIT,
            "sent_total": state.sent_count(),
            "skipped_total": state.skipped_count(),
        },
    }


@app.get("/template")
def get_template():
    return {
        "template": loader.get_message_template(),
        "path": str(state.MESSAGE_FILE),
    }


@app.post("/template")
def save_template(body: TemplateIn):
    loader.save_message_template(body.template)
    return {"ok": True}


@app.post("/send")
async def send_one(body: UrlIn):
    url = state.norm(body.url)
    if state.is_sent(url):
        raise HTTPException(409, "Already sent a message to this person")
    if state.is_skipped(url):
        raise HTTPException(409, "This person is already marked as skipped")
    if state.sent_today() >= DAILY_LIMIT:
        raise HTTPException(429, "Daily limit reached")

    row = pending().get(url)
    if not row:
        raise HTTPException(404, "Not in pending list")

    try:
        result = await _process_single_target(url, row, auto_send=True)
    except Exception as e:
        try:
            await browser.page.screenshot(path=str(state.DEBUG_SCREENSHOT))
        except Exception:
            pass
        print(f"[send] failed for {url}: {e}")
        raise HTTPException(500, f"Send failed: {e}")

    return {"ok": True, **result, "sent_today": state.sent_today()}


@app.post("/prefill")
async def prefill(body: UrlIn):
    url = state.norm(body.url)
    if state.is_sent(url):
        raise HTTPException(409, "Already sent a message to this person")
    if state.sent_today() >= DAILY_LIMIT:
        raise HTTPException(429, "Daily limit reached")

    row = pending().get(url)
    if not row:
        raise HTTPException(404, "Not in pending list")

    try:
        result = await _process_single_target(url, row, auto_send=False)
    except Exception as e:
        try:
            await browser.page.screenshot(path=str(state.DEBUG_SCREENSHOT))
        except Exception:
            pass
        print(f"[prefill] failed for {url}: {e}")
        raise HTTPException(500, f"Prefill failed: {e}")

    return {"ok": True, **result}


@app.post("/sent")
def mark_sent(body: UrlIn):
    url = state.norm(body.url)
    row = pending().get(url, {})
    state.mark(
        url,
        name=loader.get_field(row, "full_name", "first_name", "First Name"),
        company=loader.get_field(row, "company", "Company"),
    )
    return {"sent_today": state.sent_today()}


@app.post("/skip")
def mark_skip(body: UrlIn):
    url = state.norm(body.url)
    row = pending().get(url, {})
    state.mark_skipped(
        url,
        name=loader.get_field(row, "full_name", "first_name", "First Name"),
        company=loader.get_field(row, "company", "Company"),
        reason="manual_skip",
    )
    return {"ok": True}


async def _run_auto_send():
    global auto_status
    auto_status.update(
        {
            "running": True,
            "stop_requested": False,
            "current": "",
            "sent": 0,
            "skipped": 0,
            "errors": [],
            "message": "Starting automated outreach...",
        }
    )

    try:
        while not auto_status["stop_requested"]:
            if state.sent_today() >= DAILY_LIMIT:
                auto_status["message"] = f"Reached daily limit ({DAILY_LIMIT}). Stopped."
                break

            rows = pending()
            if not rows:
                auto_status["message"] = "No pending targets remaining."
                break

            url, row = next(iter(rows.items()))
            name = loader.get_field(row, "full_name", "first_name", "First Name") or url
            auto_status["current"] = name
            auto_status["message"] = f"Checking & messaging {name}..."

            try:
                result = await _process_single_target(url, row, auto_send=True)
                status = result.get("status")
                if status == "sent":
                    auto_status["sent"] += 1
                    auto_status["message"] = f"Sent DM to {name}"
                elif status == "already_messaged":
                    auto_status["skipped"] += 1
                    auto_status["message"] = f"Skipped {name} (already messaged on LinkedIn)"
            except Exception as e:
                err_msg = str(e)
                auto_status["errors"].append(f"{name}: {err_msg}")
                auto_status["message"] = f"Error on {name}: {err_msg}"
                try:
                    await browser.page.screenshot(path=str(state.DEBUG_SCREENSHOT))
                except Exception:
                    pass
                if "not logged in" in err_msg.lower():
                    break
                # Skip errored profile for now so batch doesn't loop forever on the same profile
                state.mark_skipped(
                    url,
                    name=name,
                    company=loader.get_field(row, "company", "Company"),
                    reason=f"error: {err_msg[:120]}",
                )

            if auto_status["stop_requested"] or state.sent_today() >= DAILY_LIMIT:
                continue

            delay = random.uniform(6, 12)
            auto_status["message"] += f" — waiting {delay:.0f}s..."
            for _ in range(int(delay * 2)):
                if auto_status["stop_requested"]:
                    break
                await asyncio.sleep(0.5)
    finally:
        auto_status["running"] = False
        auto_status["current"] = ""
        if auto_status["stop_requested"]:
            auto_status["message"] = "Stopped by user."


@app.post("/auto-send/start")
async def start_auto_send():
    global auto_task
    if auto_task and not auto_task.done():
        return {"ok": True, "already_running": True}
    if state.sent_today() >= DAILY_LIMIT:
        raise HTTPException(429, "Daily limit already reached for today")
    if not pending():
        raise HTTPException(400, "No pending targets to send")
    auto_task = asyncio.create_task(_run_auto_send())
    return {"ok": True}


@app.post("/auto-send/stop")
async def stop_auto_send():
    auto_status["stop_requested"] = True
    return {"ok": True}


@app.get("/auto-send/status")
def get_auto_send_status():
    return {
        **auto_status,
        "sent_today": state.sent_today(),
        "daily_limit": DAILY_LIMIT,
    }
