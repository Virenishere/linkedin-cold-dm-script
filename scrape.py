import argparse
import asyncio
import datetime as dt
import random
import re
from urllib.parse import quote_plus
from playwright.async_api import async_playwright

import loader
import state

FOUNDER_RE = re.compile(r"\b(co-?founders?|founders?|ceo|cto|chief executive)\b", re.I)
DEFAULT_MAX_PAGES = 5

JS = """
() => {
  const cardSelectors = [
    'li.reusable-search__result-container',
    'div[data-view-name="search-entity-result-universal-template"]',
    '[data-chameleon-result-urn]'
  ];
  let cards = [];
  for (const sel of cardSelectors) {
    const found = Array.from(document.querySelectorAll(sel));
    if (found.length) {
      cards = found;
      break;
    }
  }
  if (!cards.length) {
    cards = Array.from(document.querySelectorAll('main ul > li')).filter(
      li => li.querySelector('a[href*="/in/"]') && /\\b1st\\b/.test(li.innerText || '')
    );
  }

  const seen = new Set();
  const out = [];

  const extractAnchorName = (a) => {
    if (!a) return '';
    const ariaSpan = a.querySelector('span[aria-hidden="true"]');
    let txt = (ariaSpan ? ariaSpan.innerText : a.innerText) || '';
    txt = txt.replace(/\\s+/g, ' ').trim();
    txt = txt.replace(/^View\\s+/i, '').replace(/['’]s profile$/i, '').trim();
    if (!txt || /^(View|Status|LinkedIn Member|Message|Connect|Follow)/i.test(txt)) return '';
    return txt;
  };

  for (const card of cards) {
    const fullText = (card.innerText || '').trim();
    if (!/\\b1st\\b/.test(fullText)) continue;

    // Only inspect profile title links, never mutual-connection insight links
    const titleCandidates = [
      ...card.querySelectorAll('.entity-result__title-text a[href*="/in/"]'),
      ...card.querySelectorAll('span[class*="title"] a[href*="/in/"]'),
      ...card.querySelectorAll('a[href*="/in/"]')
    ];

    let primaryAnchor = null;
    let primaryName = '';
    for (const a of titleCandidates) {
      if (a.closest('[class*="insight"], [data-test-id*="insight"]')) continue;
      const text = extractAnchorName(a);
      if (text) {
        primaryAnchor = a;
        primaryName = text;
        break;
      }
    }

    if (!primaryAnchor || !primaryName) continue;

    const url = primaryAnchor.href.split('?')[0].replace(/\\/$/, '');
    if (!url.includes('/in/') || seen.has(url)) continue;
    seen.add(url);

    const primarySubtitle = (
      card.querySelector('.entity-result__primary-subtitle')?.innerText || ''
    ).replace(/\\s+/g, ' ').trim();
    const secondarySubtitle = (
      card.querySelector('.entity-result__secondary-subtitle')?.innerText || ''
    ).replace(/\\s+/g, ' ').trim();
    const summary = (
      card.querySelector('.entity-result__summary')?.innerText || ''
    ).replace(/\\s+/g, ' ').trim();

    const lines = fullText
      .split('\\n')
      .map(s => s.trim())
      .filter(Boolean);

    out.push({
      url,
      name: primaryName,
      primarySubtitle,
      secondarySubtitle,
      summary,
      lines
    });
  }
  return out;
}
"""


def _clean_company(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.split(r"\s*[|·•—]\s*", raw, maxsplit=1)[0].strip()
    return cleaned.rstrip(".,;- ")


def parse(item: dict, keyword: str, page_num: int) -> dict:
    raw_name = re.sub(r"\s*[•·]\s*1st.*$", "", item.get("name", "")).strip()
    name_parts = raw_name.split()
    first_name = name_parts[0] if name_parts else ""
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

    lines = item.get("lines", [])
    idx_1st = next((k for k, line in enumerate(lines) if re.search(r"\b1st\b", line)), -1)

    headline = item.get("primarySubtitle", "").strip()
    if not headline and idx_1st >= 0 and idx_1st + 1 < len(lines):
        headline = lines[idx_1st + 1]

    location = item.get("secondarySubtitle", "").strip()
    if not location and idx_1st >= 0 and idx_1st + 2 < len(lines):
        candidate = lines[idx_1st + 2]
        if not candidate.startswith(("Message", "Current:", "Past:", "View ")):
            location = candidate

    summary_snippet = item.get("summary", "").strip()
    if not summary_snippet:
        summary_snippet = next(
            (l for l in lines if l.startswith(("Current:", "Past:", "Summary:"))),
            "",
        )

    parts = re.split(r"\s+(?:at|@)\s+|\s+@(?=\w)", headline, maxsplit=1)
    position = parts[0].strip() if parts else headline
    company = _clean_company(parts[1]) if len(parts) > 1 else ""

    url = state.norm(item["url"])
    now = dt.datetime.now().isoformat(timespec="seconds")

    return {
        "url": url,
        "full_name": raw_name,
        "first_name": first_name,
        "last_name": last_name,
        "headline": headline,
        "position": position,
        "company": company,
        "location": location,
        "summary_snippet": summary_snippet,
        "connection_degree": "1st",
        "search_keyword": keyword,
        "search_page": page_num,
        "scraped_at": now,
        "dm_context": {
            "role": position,
            "company": company,
            "location": location,
            "hook": headline or summary_snippet,
        },
    }


def _merge_targets(existing: list[dict], new_rows: list[dict]) -> list[dict]:
    by_url = {}
    for row in existing:
        u = state.norm(row.get("url") or row.get("URL", ""))
        if u:
            by_url[u] = row
    for row in new_rows:
        u = state.norm(row["url"])
        by_url[u] = row
    return list(by_url.values())


async def scrape(keyword: str, max_pages: int, use_next: bool, force: bool) -> None:
    state.ensure_data_files()
    cache = state.load_scrape_cache()
    kw_entry = cache.get("keywords", {}).get(keyword.lower(), {})
    pages_done = set(state.get_pages_done(keyword))
    last_page = int(kw_entry.get("last_page", 0))

    if use_next:
        start_page = last_page + 1
        page_range = range(start_page, start_page + max_pages)
    else:
        page_range = range(1, max_pages + 1)

    pages_to_run = [p for p in page_range if force or p not in pages_done]
    if not pages_to_run:
        print(
            f"[scrape] Pages {page_range.start}..{page_range.stop - 1} for '{keyword}' "
            f"are already cached in {state.SCRAPE_CACHE_FILE}.\n"
            "Use `--next` to scrape newer pages or `--force` to re-scrape."
        )
        return

    existing_targets = loader.load_connections()
    already_sent = state.sent_urls()
    already_skipped = state.skipped_urls()
    newly_scraped = []

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context("./li-profile", headless=False)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)

        if "/login" in page.url or "/authwall" in page.url or "/checkpoint" in page.url:
            await page.goto("https://www.linkedin.com/login")
            input("Log in to LinkedIn in the browser, then press Enter...")

        encoded_kw = quote_plus(keyword)
        for n in page_range:
            if not force and n in pages_done:
                print(f"[cache] Skipping page {n} (already cached)")
                continue

            search_url = (
                f"https://www.linkedin.com/search/results/people/"
                f"?keywords={encoded_kw}&network=%5B%22F%22%5D&page={n}"
            )
            await page.goto(search_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
            await page.mouse.wheel(0, 4000)
            await page.wait_for_timeout(2000)

            items = await page.evaluate(JS)
            print(f"[scrape] page {n}: {len(items)} 1st-degree cards found")
            if not items:
                break

            page_urls = []
            page_founders = []
            for it in items:
                parsed = parse(it, keyword, n)
                page_urls.append(parsed["url"])
                if FOUNDER_RE.search(parsed["headline"]) or FOUNDER_RE.search(parsed["position"]):
                    page_founders.append(parsed)
                    newly_scraped.append(parsed)

            state.record_scraped_page(
                keyword=keyword,
                page_num=n,
                urls=page_urls,
                total_cards=len(items),
                founders_saved=len(page_founders),
            )
            merged = _merge_targets(existing_targets, newly_scraped)
            loader.save_connections(merged)

            await page.wait_for_timeout(random.randint(4000, 9000))

        await ctx.close()

    final_targets = loader.load_connections()
    pending_count = sum(
        1
        for r in final_targets
        if state.norm(r.get("url") or r.get("URL", "")) not in already_sent
        and state.norm(r.get("url") or r.get("URL", "")) not in already_skipped
    )
    print(
        f"[scrape] Done. Added/updated {len(newly_scraped)} founders. "
        f"Total stored: {len(final_targets)} | Pending outreach: {pending_count}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape 1st-degree LinkedIn founders")
    parser.add_argument("--keyword", default="founder", help="Search keyword (default: founder)")
    parser.add_argument(
        "--pages",
        type=int,
        default=DEFAULT_MAX_PAGES,
        help=f"Number of search pages to process (default: {DEFAULT_MAX_PAGES})",
    )
    parser.add_argument(
        "--next",
        action="store_true",
        help="Continue scraping from the next uncached page after last_page",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore page cache and re-scrape pages",
    )
    args = parser.parse_args()
    asyncio.run(scrape(args.keyword, args.pages, args.next, args.force))


if __name__ == "__main__":
    main()
