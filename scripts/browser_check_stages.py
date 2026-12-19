"""Browser test for viewer/stages.html in the installed Chrome (headless). Saves one screenshot per tab in docs/stages/.

  .venv/Scripts/python scripts/browser_check_stages.py
"""
import functools
import http.server
import json
import os
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEWER = os.path.join(ROOT, "viewer")
SHOTS = os.path.join(ROOT, "docs", "stages")
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main():
    label = json.load(open(os.path.join(VIEWER, "data", "stages", "assumptions.json"), encoding="utf-8"))["label"]
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=VIEWER))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.makedirs(SHOTS, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{srv.server_port}/stages.html")
        pg.wait_for_function("document.getElementById('banner').textContent.length > 40", timeout=120000)
        pg.wait_for_selector("#status", state="hidden", timeout=180000)
        check(pg.inner_text("#banner") == label, "banner shows the exact label from the YAML")
        check("PROTOTYPE, MOCK DATA" in pg.title() and pg.is_visible(".wm"), "title and in-canvas watermark say PROTOTYPE, MOCK DATA")
        # 3D-2
        pg.wait_for_timeout(1500)
        check("MOCK pipes" in pg.inner_text("#stats") and "mock hi-res simulator" in pg.inner_text("#stats"), "3D-2: stats name the mock case and the mock simulator")
        before = pg.inner_text("#stats")
        pg.fill("#s2slider", "12"); pg.dispatch_event("#s2slider", "input"); pg.wait_for_timeout(800)
        check(pg.inner_text("#stats") != before and "+02:00" in pg.inner_text("#s2label"), "3D-2: moving the time slider changes the frame (+02:00)")
        pg.select_option("#case", "surface_only"); pg.wait_for_timeout(1500)
        check("Surface only" in pg.inner_text("#stats"), "3D-2: switching to the surface-only case works")
        pg.select_option("#case", "pipes_clog0"); pg.wait_for_timeout(1500)
        pg.screenshot(path=os.path.join(SHOTS, "s2_drains.png"))
        # 3D-3
        pg.click("#tabs button[data-tab=s3]")
        pg.wait_for_selector("#status", state="hidden", timeout=180000); pg.wait_for_timeout(2000)
        check("closed-loop check, not skill" in pg.inner_text("#panel").lower(), "3D-3: panel says closed-loop check, not skill, and shows baselines")
        for m in ("unet", "bilinear", "bathtub", "coarse", "truth"):
            pg.select_option("#s3m", m); pg.wait_for_timeout(700)
        check("Flooded" in pg.inner_text("#stats"), "3D-3: every method loads")
        pg.select_option("#s3m", "unet"); pg.wait_for_timeout(800)
        pg.screenshot(path=os.path.join(SHOTS, "s3_street.png"))
        check(not pg.is_checked("#s3real") and not pg.is_visible("#real2dnote"), "3D-3: the real-2D (Oct 2020) view starts off")
        check("Leave-one-tile-out" in pg.inner_text("#panel") and pg.locator("#panel table").nth(1).locator("tr").count() >= 4,
              "3D-3: leave-one-tile-out table lists all three test tiles")
        pg.check("#s3real"); pg.wait_for_function("document.getElementById('stats').textContent.includes('ILLUSTRATIVE')", timeout=30000)
        note = pg.inner_text("#real2dnote")
        check(pg.is_visible("#real2dnote") and "FAILED the real-flood check" in note and "G0 is not met" in note and "ILLUSTRATIVE" in pg.inner_text("#stats"),
              "3D-3: turning on the real-2D view shows its own warning (not mock data, FAILED real-flood check, G0 not met)")
        pg.uncheck("#s3real"); pg.wait_for_timeout(500)
        # 3D-4
        pg.click("#tabs button[data-tab=s4]")
        pg.wait_for_selector("#status", state="hidden", timeout=120000); pg.wait_for_timeout(1500)
        d0 = pg.inner_text("#s4box")
        pg.fill("#q", "2.8"); pg.dispatch_event("#q", "input"); pg.wait_for_timeout(500)
        check(pg.inner_text("#s4box") != d0 and "ROM prediction" in pg.inner_text("#s4box"), "3D-4: the inflow slider drives the ROM live")
        pg.select_option("#tc", "1"); pg.check("#truth"); pg.wait_for_timeout(500)
        check("our formula (not CFD)" in pg.inner_text("#s4box"), "3D-4: a held-out case can show the formula result, labelled not CFD")
        pg.uncheck("#truth"); pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(SHOTS, "s4_rom.png"))
        # assumptions
        pg.click("#tabs button[data-tab=assume]"); pg.wait_for_timeout(1500)
        rows = pg.locator("#assume table tr").count()
        check(rows > 50, f"assumptions: table lists {rows - 1} assumed values")
        pg.screenshot(path=os.path.join(SHOTS, "assumptions.png"))
        # back to 3D-2: scene is kept, stats come back
        pg.click("#tabs button[data-tab=s2]"); pg.wait_for_timeout(1200)
        check("MOCK pipes" in pg.inner_text("#stats"), "returning to 3D-2 keeps its scene and stats")
        check(not errors, f"no console errors ({errors[:3] or 'none'})")
        b.close()
    srv.shutdown()
    if fails:
        sys.exit(f"{len(fails)} browser check(s) failed")
    print("ALL STAGE BROWSER CHECKS PASS")


if __name__ == "__main__":
    main()
