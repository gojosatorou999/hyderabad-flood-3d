"""Browser test for the 3D-2 demo nala layer, in the installed Chrome (headless).

  .venv/Scripts/python scripts/browser_check_demo.py [--screenshot data_audit/demo_drains_banner.png]

Checks: the layer starts off with no banner; turning it on shows the exact banner and legend entry and changes no
depth, stats or score text (hover depths at fixed points included); the banner stays when the storm changes; turning it
off hides the banner; no console errors. Exits non-zero on any failure.
"""
import argparse
import functools
import http.server
import os
import re
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEWER = os.path.join(ROOT, "viewer")
POINTS = [(0.45, 0.55), (0.5, 0.62), (0.55, 0.66), (0.6, 0.58), (0.42, 0.7), (0.65, 0.5)]
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    h = functools.partial(QuietHandler, directory=VIEWER)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def snapshot(page):
    box = page.locator("#view canvas").bounding_box()
    tips = []
    for fx, fy in POINTS:
        page.mouse.move(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        page.wait_for_timeout(150)
        tips.append(page.inner_text("#tip") if page.is_visible("#tip") else "")
    return dict(stats=page.inner_text("#stats"), scores=page.inner_text("#scores"), time=page.inner_text("#time"), tips=tips)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--screenshot", default=os.path.join(ROOT, "data_audit", "demo_drains_banner.png"))
    shot = ap.parse_args().screenshot
    label = re.search(r"const DEMO_LABEL = '([^']*)'", open(os.path.join(VIEWER, "app.js"), encoding="utf-8").read()).group(1)
    srv = serve()
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{srv.server_port}/")
        page.wait_for_selector("#status", state="hidden", timeout=60000)

        check(not page.is_checked("#demoDrains") and not page.is_visible("#demoBanner") and not page.is_visible("#demoLegend"),
              "starts off: checkbox unchecked, no banner, no legend entry")
        before = snapshot(page)
        check(any("Water depth" in t for t in before["tips"]), f"hover reads depths ({sum('Water depth' in t for t in before['tips'])}/{len(POINTS)} points on terrain)")

        page.check("#demoDrains")
        page.wait_for_timeout(1500)
        banner = page.inner_text("#demoBanner") if page.is_visible("#demoBanner") else ""
        check(banner == label, "layer on: banner visible with the exact label")
        legend = page.inner_text("#demoLegend") if page.is_visible("#demoLegend") else ""
        check("not GHMC data" in legend and "not a check" in legend, "layer on: legend entry visible (not GHMC data; same OSM source, not a check)")
        after = snapshot(page)
        for k in ("stats", "scores", "time", "tips"):
            check(before[k] == after[k], f"layer on: {k} unchanged")
        page.locator("#panel").evaluate("el => el.scrollTop = el.scrollHeight")
        page.wait_for_timeout(200)
        check(page.locator("#demoBanner").bounding_box()["y"] < 60, "layer on: banner stays at the top of the panel while it scrolls")
        page.locator("#panel").evaluate("el => el.scrollTop = 0")
        page.wait_for_timeout(1200)
        if shot:
            os.makedirs(os.path.dirname(shot), exist_ok=True)
            page.screenshot(path=shot)
            print(f"screenshot: {shot}")

        page.select_option("#storm", "design_T25_3h")
        page.wait_for_selector("#status", state="hidden", timeout=60000)
        check(page.is_visible("#demoBanner") and page.inner_text("#demoBanner") == label, "storm change: banner still visible")

        page.uncheck("#demoDrains")
        page.wait_for_timeout(300)
        check(not page.is_visible("#demoBanner") and not page.is_visible("#demoLegend"), "layer off: banner and legend entry hidden")
        check(not errors, f"no console errors ({errors or 'none'})")
        browser.close()
    srv.shutdown()
    if fails:
        sys.exit(f"{len(fails)} browser check(s) failed")
    print("ALL BROWSER CHECKS PASS")


if __name__ == "__main__":
    main()
