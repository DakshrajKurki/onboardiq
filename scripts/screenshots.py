"""Capture README screenshots of the running app (python scripts/screenshots.py http://127.0.0.1:8000 docs/img)."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
out = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/img")
out.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    exe = "/usr/bin/google-chrome" if Path("/usr/bin/google-chrome").exists() else None
    browser = p.chromium.launch(executable_path=exe)
    page = browser.new_page(viewport={"width": 1512, "height": 945}, device_scale_factor=1)
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(base, wait_until="networkidle")
    page.wait_for_selector(".demo-item")
    page.screenshot(path=str(out / "landing.png"))
    page.click("text=Shree Stone export register")
    page.wait_for_selector(".rcard")
    page.wait_for_timeout(1200)
    page.screenshot(path=str(out / "workspace.png"))
    page.keyboard.press("a")
    page.wait_for_timeout(320)
    page.screenshot(path=str(out / "stamp.png"))
    page.wait_for_timeout(900)
    page.keyboard.press("e")
    page.wait_for_timeout(300)
    page.screenshot(path=str(out / "edit.png"))
    page.keyboard.press("Escape")
    page.keyboard.press("3")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(out / "agent_log.png"))
    page.keyboard.press("2")
    page.wait_for_timeout(300)
    page.screenshot(path=str(out / "fixes.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    page.keyboard.press("1")
    page.wait_for_timeout(500)
    page.screenshot(path=str(out / "mobile.png"), full_page=False)
    browser.close()
    print("console errors:", errors[:5])
