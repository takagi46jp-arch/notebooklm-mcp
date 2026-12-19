"""NotebookLM MCP Server - Playwright-based browser automation for NotebookLM."""

import asyncio
import json
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP
from playwright.async_api import async_playwright, BrowserContext, Page

NOTEBOOKLM_URL = "https://notebooklm.google.com"

# Dedicated Chrome profile directory — persists login between sessions
PROFILE_DIR = Path(__file__).parent / "chrome_profile"

# System Chrome paths to try (macOS)
CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]

mcp = FastMCP("notebooklm")

_playwright = None
_context: Optional[BrowserContext] = None


async def _get_context() -> BrowserContext:
    """Return a persistent browser context, creating it if needed."""
    global _playwright, _context

    if _context is not None:
        return _context

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    _playwright = await async_playwright().start()

    executable = next((p for p in CHROME_PATHS if Path(p).exists()), None)

    launch_kwargs: dict = dict(
        user_data_dir=str(PROFILE_DIR),
        headless=False,
        args=["--no-first-run", "--no-default-browser-check", "--disable-blink-features=AutomationControlled"],
        ignore_default_args=["--enable-automation"],
    )
    if executable:
        launch_kwargs["executable_path"] = executable

    _context = await _playwright.chromium.launch_persistent_context(**launch_kwargs)
    return _context


async def _get_page() -> Page:
    ctx = await _get_context()
    page = await ctx.new_page()
    return page


async def _is_authenticated(page: Page) -> bool:
    """Return True if the current page is the NotebookLM main screen."""
    url = page.url
    return (
        "notebooklm.google.com" in url
        and "accounts.google.com" not in url
        and "signin" not in url
        and "signup" not in url
    )


# ── Tools ──────────────────────────────────────────────────────────────────────

@mcp.tool()
async def authenticate() -> str:
    """
    Open NotebookLM in a Chrome window so you can log in with Google.
    This only needs to be done ONCE — login is saved to a local Chrome profile.
    After logging in, come back here and the other tools will work automatically.
    """
    page = await _get_page()
    await page.bring_to_front()

    # Go to Google sign-in directly to avoid sign-up confusion
    await page.goto("https://accounts.google.com/signin/v2/identifier?continue=" +
                    "https%3A%2F%2Fnotebooklm.google.com%2F&service=lso&osid=1"
                    "&flowName=GlifWebSignIn&flowEntry=ServiceLogin")
    await page.bring_to_front()

    current_url = page.url
    print(f"[NotebookLM MCP] Browser opened. URL: {current_url}")

    # If already logged in, go straight to NotebookLM
    if await _is_authenticated(page):
        await page.close()
        return "Already authenticated. Session active."

    print("[NotebookLM MCP] Waiting for Google login (up to 5 minutes)...")

    # Poll every 3 seconds for up to 5 minutes
    for _ in range(100):
        await asyncio.sleep(3)
        try:
            url = page.url
        except Exception:
            break
        if await _is_authenticated(page):
            await page.close()
            return "Login successful! Chrome profile saved. You can now use list_notebooks, open_notebook, ask_question."

    final_url = page.url
    await page.close()
    return (
        f"Login timed out (5 min). Last URL: {final_url}\n"
        "If you completed login, run authenticate again to verify."
    )


@mcp.tool()
async def list_notebooks() -> str:
    """List all notebooks visible on the NotebookLM home screen."""
    page = await _get_page()

    try:
        await page.goto(NOTEBOOKLM_URL)
        await page.wait_for_load_state("networkidle", timeout=20000)

        if not await _is_authenticated(page):
            return "Not authenticated. Run the authenticate tool first."

        # Parse the page text to extract notebook titles
        # Structure: "最近のノートブック\n...\n<title>\n<date>·<N> 個のソース"
        body_text = await page.inner_text("body")

        notebooks = []
        lines = [l.strip() for l in body_text.splitlines() if l.strip()]

        # Find the "最近のノートブック" section and collect entries
        in_recent = False
        for i, line in enumerate(lines):
            if "最近のノートブック" in line:
                in_recent = True
                continue
            if not in_recent:
                continue
            # Source count line pattern: "yyyy/mm/dd·N 個のソース"
            if "個のソース" in line:
                # The title is the line just before this one (skip icon lines)
                if i > 0:
                    title_candidate = lines[i - 1]
                    # Skip lines that look like icons/UI
                    if not any(c in title_candidate for c in ["more_vert", "add", "arrow"]):
                        notebooks.append({"title": title_candidate, "detail": line})

        if notebooks:
            lines_out = ["あなたのノートブック:"]
            for i, nb in enumerate(notebooks, 1):
                lines_out.append(f"  {i}. {nb['title']}  ({nb['detail']})")
            return "\n".join(lines_out)

        # Fallback: return raw page text so user can see what's there
        return f"Could not parse notebooks. Raw page text:\n{body_text[:2000]}"

    finally:
        await page.close()


@mcp.tool()
async def open_notebook(notebook_title: str) -> str:
    """
    Open a NotebookLM notebook by title (partial match OK).
    Returns sources and notes found in that notebook.

    Args:
        notebook_title: Part of the notebook's title.
    """
    page = await _get_page()

    try:
        await page.goto(NOTEBOOKLM_URL)
        await page.wait_for_load_state("networkidle", timeout=20000)

        if not await _is_authenticated(page):
            return "Not authenticated. Run the authenticate tool first."

        # Click the first element containing the title text
        locator = page.get_by_text(notebook_title, exact=False).first
        if not await locator.is_visible():
            return f"No notebook matching '{notebook_title}' found on screen."

        await locator.click()
        await page.wait_for_load_state("networkidle", timeout=20000)

        url = page.url
        body = await page.inner_text("body")

        return (
            f"Opened notebook: {notebook_title}\n"
            f"URL: {url}\n\n"
            f"Page content (first 3000 chars):\n{body[:3000]}"
        )

    finally:
        await page.close()


@mcp.tool()
async def ask_question(notebook_title: str, question: str) -> str:
    """
    Open a notebook and submit a question to NotebookLM's chat.
    Returns the AI-generated answer.

    Args:
        notebook_title: Part of the notebook's title.
        question: The question to ask.
    """
    page = await _get_page()

    try:
        await page.goto(NOTEBOOKLM_URL)
        await page.wait_for_load_state("networkidle", timeout=20000)

        if not await _is_authenticated(page):
            return "Not authenticated. Run the authenticate tool first."

        # Open the notebook
        locator = page.get_by_text(notebook_title, exact=False).first
        if not await locator.is_visible():
            return f"No notebook matching '{notebook_title}' found."

        await locator.click()
        await page.wait_for_load_state("networkidle", timeout=20000)

        # Find and fill the chat textarea
        textarea = page.locator("textarea").last
        await textarea.click()
        await textarea.fill(question)
        await page.keyboard.press("Enter")

        # Wait for response to appear (poll up to 60 s)
        await asyncio.sleep(4)
        last_text = ""
        for _ in range(20):
            await asyncio.sleep(3)
            body = await page.inner_text("body")
            # Simple heuristic: response has grown
            if len(body) > len(last_text) + 100:
                last_text = body
            else:
                break  # text has stabilised

        return f"Question: {question}\n\nPage content after response:\n{last_text[-3000:]}"

    finally:
        await page.close()


@mcp.tool()
async def add_source_url(notebook_url: str, source_url: str) -> str:
    """
    Add a website URL as a source to a NotebookLM notebook.

    Args:
        notebook_url: Full URL of the notebook, e.g. https://notebooklm.google.com/notebook/xxxx
        source_url: The website URL to add as a source.
    """
    page = await _get_page()

    try:
        await page.goto(notebook_url)
        await page.wait_for_load_state("networkidle", timeout=30000)

        if not await _is_authenticated(page):
            return "Not authenticated. Run the authenticate tool first."

        # Click the "Add source" / "+" button in the Sources panel
        add_btn = page.get_by_role("button", name="Add source").first
        if not await add_btn.is_visible(timeout=5000):
            # Fallback: look for a button with a "+" icon near "Sources"
            add_btn = page.locator("button[aria-label*='Add']").first
        await add_btn.click()
        await asyncio.sleep(1)

        # In the dialog, click "Website" / "Link" option
        for label in ["Website", "Link", "ウェブサイト", "リンク"]:
            btn = page.get_by_text(label, exact=True).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                break
        await asyncio.sleep(1)

        # Fill in the URL input
        url_input = page.get_by_role("textbox").first
        await url_input.click()
        await url_input.fill(source_url)
        await asyncio.sleep(0.5)

        # Click Insert / Add / 挿入
        for label in ["Insert", "Add", "挿入", "追加"]:
            btn = page.get_by_role("button", name=label).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                break
        await asyncio.sleep(2)

        return f"Added source: {source_url}"

    except Exception as e:
        return f"Error adding source {source_url}: {e}"
    finally:
        await page.close()


@mcp.tool()
async def add_source_urls(notebook_url: str, source_urls: list[str]) -> str:
    """
    Add multiple website URLs as sources to a NotebookLM notebook.

    Args:
        notebook_url: Full URL of the notebook.
        source_urls: List of website URLs to add as sources.
    """
    results = []
    for url in source_urls:
        result = await add_source_url(notebook_url, url)
        results.append(result)
        await asyncio.sleep(1)
    return "\n".join(results)


@mcp.tool()
async def get_page_text(notebook_title: str = "") -> str:
    """
    Get the visible text of the NotebookLM page (home or a specific notebook).
    Useful for understanding what's on screen or debugging selectors.

    Args:
        notebook_title: Leave empty for the home screen; or enter a title to open that notebook first.
    """
    page = await _get_page()

    try:
        await page.goto(NOTEBOOKLM_URL)
        await page.wait_for_load_state("networkidle", timeout=20000)

        if notebook_title:
            locator = page.get_by_text(notebook_title, exact=False).first
            if await locator.is_visible():
                await locator.click()
                await page.wait_for_load_state("networkidle", timeout=20000)

        text = await page.inner_text("body")
        url = page.url
        if len(text) > 4000:
            text = text[:4000] + f"\n\n[... truncated — total {len(text)} chars]"

        return f"URL: {url}\n\n{text}"

    finally:
        await page.close()


if __name__ == "__main__":
    mcp.run()
