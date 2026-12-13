import re
from playwright.async_api import async_playwright

MSG_SELECTOR = (
    "a[href*='/messaging/compose'], "
    "button[aria-label^='Message'], "
    "a[aria-label^='Message']"
)

class Browser:
    async def start(self):
        self.pw = await async_playwright().start()
        # Persistent profile: log in once, the session is saved
        self.ctx = await self.pw.chromium.launch_persistent_context(
            "./li-profile", headless=False)
        self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        await self.page.goto("https://www.linkedin.com/login")

    async def stop(self):
        await self.ctx.close()
        await self.pw.stop()

    async def prefill(self, url, text):
        p = self.page
        await p.bring_to_front()
        await p.goto(url, wait_until="domcontentloaded")
        await p.wait_for_timeout(3000)

        # Close any popup/dialog that may be blocking the page
        await p.keyboard.press("Escape")
        await p.wait_for_timeout(500)

        loc = p.locator(MSG_SELECTOR)
        await loc.first.wait_for(state="attached", timeout=15000)

        # Click the first visible, clickable match (skips hidden/inert copies)
        clicked = False
        for i in range(await loc.count()):
            el = loc.nth(i)
            try:
                if await el.is_visible():
                    await el.click(timeout=3000)
                    clicked = True
                    break
            except Exception:
                continue

        # Fallback: open the compose link directly
        if not clicked:
            href = await loc.first.get_attribute("href")
            if not href:
                raise Exception("Message button found but not clickable")
            await p.goto(href, wait_until="domcontentloaded")
            await p.wait_for_timeout(3000)

        box = p.locator("div[role='textbox'][contenteditable='true']").last
        await box.wait_for(timeout=15000)
        await box.click()

        lines = text.split("\n")
        for i, line in enumerate(lines):
            if line:
                await p.keyboard.insert_text(line)
            if i < len(lines) - 1:
                await p.keyboard.press("Shift+Enter")