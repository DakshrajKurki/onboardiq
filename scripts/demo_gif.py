"""Record the README demo GIF from a running server: python scripts/demo_gif.py http://127.0.0.1:8000 docs/img/demo.gif"""
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
out = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/img/demo.gif")
tmp = Path(tempfile.mkdtemp())
frames = []


def snap(page, hold_ms=0, step=110):
    """Capture frames for `hold_ms` (one every `step` ms)."""
    n = max(1, hold_ms // step)
    for _ in range(n):
        p = tmp / f"f{len(frames):04d}.jpg"
        page.screenshot(path=str(p), type="jpeg", quality=85)
        frames.append(p)
        page.wait_for_timeout(step)


with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path="/usr/bin/google-chrome" if Path("/usr/bin/google-chrome").exists() else None)
    page = b.new_page(viewport={"width": 1280, "height": 800})
    page.goto(base, wait_until="networkidle")
    page.wait_for_selector(".demo-item")
    snap(page, 1400)
    page.click("text=Shree Stone export register")
    page.wait_for_selector(".rcard")
    snap(page, 1800)
    for key, hold in [("a", 1100), ("a", 1100), ("j", 500), ("e", 900)]:
        page.keyboard.press(key)
        snap(page, hold)
    page.keyboard.type("port")
    snap(page, 700)
    page.keyboard.press("Escape")
    page.keyboard.press("3")
    snap(page, 2600)
    page.keyboard.press("1")
    snap(page, 1200)
    b.close()

subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "9", "-i", str(tmp / "f%04d.jpg"),
                "-vf", "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer",
                str(out)], check=True)
print(out, out.stat().st_size // 1024, "KB,", len(frames), "frames")
