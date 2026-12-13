from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import state
from loader import load_connections, render
from browser import Browser

DAILY_LIMIT = 15
browser = Browser()

@asynccontextmanager
async def lifespan(app):
    await browser.start()
    yield
    await browser.stop()

app = FastAPI(lifespan=lifespan)

class UrlIn(BaseModel):
    url: str

SKIP_SAME_COMPANY = False  # True = also skip other founders at a company you've messaged

def pending():
    done = state.sent_urls()
    cos = state.sent_companies() if SKIP_SAME_COMPANY else set()
    out = {}
    for r in load_connections():
        if state.norm(r["URL"]) in done:
            continue
        if r.get("Company") and r["Company"].lower() in cos:
            continue
        out[r["URL"]] = r
    return out

@app.get("/", response_class=HTMLResponse)
def index():
    return Path("static/index.html").read_text(encoding="utf-8")

@app.get("/targets")
def targets():
    return [{"url": u,
             "name": r.get("First Name", ""),
             "company": r.get("Company", ""),
             "position": r.get("Position", ""),
             "message": render(r)}
            for u, r in pending().items()]

@app.post("/prefill")
async def prefill(body: UrlIn):
    if state.sent_today() >= DAILY_LIMIT:
        raise HTTPException(429, "Daily limit reached")
    row = pending().get(body.url)
    if not row:
        raise HTTPException(404, "Not in pending list")
    try:
        await browser.prefill(body.url, render(row))
    except Exception as e:
        try:
            await browser.page.screenshot(path="debug.png")
        except Exception:
            pass
        print(f"[prefill] failed for {body.url}: {e}")
        raise HTTPException(500, f"Prefill failed: {e}")
    return {"ok": True}

@app.post("/sent")
def sent(body: UrlIn):
    row = pending().get(body.url, {})
    state.mark(body.url, row.get("First Name", ""), row.get("Company", ""))
    return {"sent_today": state.sent_today()}