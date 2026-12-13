from playwright.async_api import async_playwright

MAIN_MSG_SELECTOR = (
    "main section a[href*='/messaging/compose'], "
    "main section button[aria-label^='Message'], "
    "main section a[aria-label^='Message']"
)

CLOSE_CHAT_SELECTOR = (
    "button[data-control-name='overlay.close_conversation_window'], "
    "button.msg-overlay-bubble-header__control--close, "
    "button[aria-label^='Close your conversation'], "
    "button[aria-label^='Close conversation']"
)

SEND_BTN_SELECTOR = (
    "button.msg-form__send-button, "
    "button.msg-form__send-btn, "
    "button[aria-label='Send'], "
    "form.msg-form button[type='submit']"
)


class Browser:
    def __init__(self):
        self.pw = None
        self.ctx = None
        self.page = None

    async def start(self):
        self.pw = await async_playwright().start()
        self.ctx = await self.pw.chromium.launch_persistent_context(
            "./li-profile", headless=False
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        await self.page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded")

    async def stop(self):
        if self.ctx:
            await self.ctx.close()
        if self.pw:
            await self.pw.stop()

    async def _ensure_logged_in(self):
        url = self.page.url or ""
        if any(p in url for p in ("/login", "/authwall", "/checkpoint")):
            raise RuntimeError(
                "LinkedIn is not logged in. Please sign in inside the Chromium window and try again."
            )

    async def _close_open_chats(self):
        p = self.page
        close_btns = p.locator(CLOSE_CHAT_SELECTOR)
        for _ in range(5):
            count = await close_btns.count()
            if count == 0:
                break
            closed_any = False
            for i in range(count):
                btn = close_btns.nth(i)
                try:
                    if await btn.is_visible():
                        await btn.click(timeout=2000)
                        closed_any = True
                        await p.wait_for_timeout(300)
                        # Confirm discard if LinkedIn asks about unsent draft
                        discard = p.locator("button:has-text('Discard')").first
                        if await discard.count() and await discard.is_visible():
                            await discard.click(timeout=1500)
                            await p.wait_for_timeout(250)
                        break
                except Exception:
                    continue
            if not closed_any:
                break

    async def _verify_profile_page(self, expected_name: str) -> str:
        p = self.page
        await self._ensure_logged_in()

        h1 = p.locator("main h1").first
        await h1.wait_for(state="visible", timeout=15000)
        actual_name = (await h1.inner_text()).strip()

        if expected_name:
            expected_tokens = [t.lower() for t in expected_name.split() if len(t) > 1]
            actual_lower = actual_name.lower()
            if expected_tokens and not any(tok in actual_lower for tok in expected_tokens):
                raise RuntimeError(
                    f"Profile mismatch: expected '{expected_name}', but loaded '{actual_name}' ({p.url})"
                )
        return actual_name

    async def _click_message_button(self, expected_name: str):
        p = self.page
        loc = p.locator(MAIN_MSG_SELECTOR)
        await loc.first.wait_for(state="attached", timeout=15000)

        first_token = expected_name.split()[0].lower() if expected_name else ""
        count = await loc.count()

        # Pass 1: prefer visible Message button matching target's first name in main profile section
        candidates = []
        for i in range(count):
            el = loc.nth(i)
            try:
                if not await el.is_visible():
                    continue
                label = (await el.get_attribute("aria-label") or "").lower()
                text = (await el.inner_text() or "").lower()
                if "unlock" in text or "subscribe" in text or "inmail" in label:
                    continue
                candidates.append((el, label))
            except Exception:
                continue

        if first_token:
            for el, label in candidates:
                if first_token in label:
                    await el.click(timeout=4000)
                    return

        if candidates:
            await candidates[0][0].click(timeout=4000)
            return

        # Fallback: direct compose href from main section
        href = await loc.first.get_attribute("href")
        if not href:
            raise RuntimeError("Message button found on profile, but none was clickable")
        if href.startswith("/"):
            href = f"https://www.linkedin.com{href}"
        await p.goto(href, wait_until="domcontentloaded")
        await p.wait_for_timeout(3000)

    async def _get_active_chat(self, expected_name: str):
        p = self.page
        # Prefer the active overlay bubble or main messaging thread container
        containers = p.locator(
            "div.msg-overlay-conversation-bubble--is-active, "
            "div.msg-overlay-conversation-bubble, "
            "div.msg-thread, "
            "main.msg-s-message-list-container"
        )
        box = None
        active_container = None

        box_loc = p.locator("div[role='textbox'][contenteditable='true']")
        await box_loc.last.wait_for(state="visible", timeout=15000)

        if await containers.count() > 0:
            active_container = containers.last
            scoped_box = active_container.locator("div[role='textbox'][contenteditable='true']").last
            if await scoped_box.count() > 0:
                box = scoped_box

        if box is None:
            box = box_loc.last

        # Verify opened chat recipient header matches target if visible
        if expected_name and active_container is not None:
            header_loc = active_container.locator(
                ".msg-overlay-bubble-header__title, .msg-entity-lockup__entity-title, h2"
            ).first
            try:
                if await header_loc.count() > 0 and await header_loc.is_visible():
                    header_name = (await header_loc.inner_text()).strip().lower()
                    tokens = [t.lower() for t in expected_name.split() if len(t) > 1]
                    if header_name and tokens and not any(t in header_name for t in tokens):
                        await self._close_open_chats()
                        raise RuntimeError(
                            f"Chat window mismatch: expected '{expected_name}', got '{header_name}'"
                        )
            except RuntimeError:
                raise
            except Exception:
                pass

        return active_container, box

    async def _has_existing_messages(self, container) -> int:
        p = self.page
        # Allow LinkedIn to fetch conversation history inside the chat modal
        await p.wait_for_timeout(1500)
        scope = container if container is not None else p
        msg_bodies = scope.locator(
            ".msg-s-event-listitem__body, .msg-s-event-listitem__message-bubble"
        )
        count = await msg_bodies.count()
        non_empty = 0
        for i in range(count):
            try:
                txt = (await msg_bodies.nth(i).inner_text()).strip()
                if txt:
                    non_empty += 1
            except Exception:
                continue
        return non_empty

    async def send_dm(
        self,
        url: str,
        text: str,
        expected_name: str = "",
        auto_send: bool = True,
    ) -> dict:
        p = self.page
        await p.bring_to_front()

        # Close any previously open chat bubbles so we never type into the wrong person's box
        await self._close_open_chats()

        await p.goto(url, wait_until="domcontentloaded")
        await p.wait_for_timeout(2500)

        # Dismiss any popup/modal that might obscure the profile
        await p.keyboard.press("Escape")
        await p.wait_for_timeout(400)

        actual_name = await self._verify_profile_page(expected_name)
        await self._click_message_button(expected_name or actual_name)

        container, box = await self._get_active_chat(expected_name or actual_name)

        # Check if we already exchanged messages with this person on LinkedIn
        existing_count = await self._has_existing_messages(container)
        if existing_count > 0:
            await self._close_open_chats()
            return {
                "status": "already_messaged",
                "profile_name": actual_name,
                "existing_messages": existing_count,
            }

        # Focus textbox and clear any residual draft
        await box.click()
        await p.keyboard.press("Meta+a")
        await p.keyboard.press("Control+a")
        await p.keyboard.press("Backspace")
        await p.wait_for_timeout(200)

        lines = text.split("\n")
        for i, line in enumerate(lines):
            if line:
                await p.keyboard.insert_text(line)
            if i < len(lines) - 1:
                await p.keyboard.press("Shift+Enter")

        if not auto_send:
            return {"status": "prefilled", "profile_name": actual_name}

        await p.wait_for_timeout(600)
        scope = container if container is not None else p
        send_btn = scope.locator(SEND_BTN_SELECTOR).first

        sent_clicked = False
        if await send_btn.count() > 0:
            try:
                if await send_btn.is_visible() and await send_btn.is_enabled():
                    await send_btn.click(timeout=5000)
                    sent_clicked = True
            except Exception:
                sent_clicked = False

        if not sent_clicked:
            # Fallback if LinkedIn account is configured for Enter-to-send
            await box.press("Enter")

        await p.wait_for_timeout(1800)
        await self._close_open_chats()
        return {"status": "sent", "profile_name": actual_name}

    async def prefill(self, url: str, text: str, expected_name: str = "") -> dict:
        return await self.send_dm(url, text, expected_name=expected_name, auto_send=False)
