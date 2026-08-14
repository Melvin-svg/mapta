"""Playwright-backed browser tool. Used for recon (rendered-page inspection)
and as the XSS validation oracle (reviewed plan §25.2 Gap 2): a headless
browser visits a URL and reports whether an injected marker actually
executed as script, rather than trusting a reflected string match.
"""
from __future__ import annotations

from typing import Any

XSS_CANARY_FN = "__mapta_xss_canary__"


def browser_action(
    *,
    url: str | None = None,
    action: str = "visit",
    wait_ms: int = 1500,
    category: str | None = None,
    payload_class: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    if url is None:
        raise ValueError("browser_action requires 'url'")

    from playwright.sync_api import sync_playwright

    xss_fired = {"value": False}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        # Expose a function the page can call; if injected script executes,
        # it calls this to prove real execution (not just reflection).
        page.expose_function(XSS_CANARY_FN, lambda: xss_fired.__setitem__("value", True))
        page.add_init_script(
            f"window.{XSS_CANARY_FN}_marker = true;"
        )

        page.goto(url, wait_until="networkidle", timeout=15000)
        page.wait_for_timeout(wait_ms)

        title = page.title()
        content = page.content()
        console_errors: list[str] = []
        browser.close()

    return {
        "url": url,
        "action": action,
        "title": title,
        "content_len": len(content),
        "xss_executed": xss_fired["value"],
    }
