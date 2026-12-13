import asyncio, json, random, re
from playwright.async_api import async_playwright

FOUNDER = re.compile(r"\b(co-?founders?|founders?)\b", re.I)
MAX_PAGES = 5  # keep this low

JS = """
() => {
  const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[href*="/in/"]')) {
    const url = a.href.split('?')[0].replace(/\\/$/, '');
    if (seen.has(url)) continue;
    let el = a, text = '';
    for (let i = 0; i < 8 && el.parentElement; i++) {
      el = el.parentElement;
      text = el.innerText || '';
      if (/\\b1st\\b/.test(text) && text.split('\\n').length >= 3) break;
    }
    if (!/\\b1st\\b/.test(text)) continue;
    seen.add(url);
    out.push({url, lines: text.split('\\n').map(s => s.trim()).filter(Boolean)});
  }
  return out;
}
"""

def parse(item):
    lines = item["lines"]
    name = next((l for l in lines if not l.startswith(("View", "Status"))), lines[0])
    i = next((k for k, l in enumerate(lines) if "1st" in l), 0)
    headline = lines[i + 1] if i + 1 < len(lines) else ""
    m = re.split(r"\s(?:at|@)\s", headline, maxsplit=1)
    company = m[1].strip() if len(m) > 1 else ""
    return {"First Name": name.split()[0], "Company": company,
            "Position": headline, "URL": item["url"]}

async def main():
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context("./li-profile", headless=False)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.linkedin.com/login")
        input("Log in if needed, then press Enter...")

        results = {}
        for n in range(1, MAX_PAGES + 1):
            await page.goto("https://www.linkedin.com/search/results/people/"
                            f"?keywords=founder&network=%5B%22F%22%5D&page={n}")
            await page.wait_for_timeout(4000)
            await page.mouse.wheel(0, 4000)
            await page.wait_for_timeout(2000)
            items = await page.evaluate(JS)
            print(f"page {n}: {len(items)} cards", items[:1])
            if not items:
                break
            for it in items:
                r = parse(it)
                if FOUNDER.search(r["Position"]):
                    results[r["URL"]] = r
            await page.wait_for_timeout(random.randint(5000, 12000))

        json.dump(list(results.values()), open("data/targets.json", "w"), indent=2)
        print(f"Saved {len(results)} founders")
        await ctx.close()

asyncio.run(main())