"""Browser test for the city map and 3D buildings in the main viewer (installed Chrome, headless).

  .venv/Scripts/python scripts/browser_check_city.py
Screenshots go to docs/city/.
"""
import functools
import http.server
import os
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEWER = os.path.join(ROOT, "viewer")
SHOTS = os.path.join(ROOT, "docs", "city")
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=VIEWER))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.makedirs(SHOTS, exist_ok=True)
    errors, external, requested = [], [], []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("request", lambda r: (requested.append(r.url), external.append(r.url) if not r.url.startswith(f"http://127.0.0.1:{srv.server_port}/") and not r.url.startswith("data:") else None))
        pg.goto(f"http://127.0.0.1:{srv.server_port}/")
        pg.wait_for_selector("#status", state="hidden", timeout=180000)
        pg.wait_for_function("document.getElementById('bldgNote').textContent.length > 40", timeout=240000)
        note = pg.inner_text("#bldgNote")
        check("OpenStreetMap" in note and "ASSUMED" in note and "context only" in note, "buildings note: OSM map, ASSUMED heights, context only")
        check(pg.locator("#basemap button.on").get_attribute("data-v") == "osm", "the city map (OSM) is the default base map")
        fps = pg.evaluate("""() => new Promise((res) => { let n = 0; const t0 = performance.now();
            const f = () => { n++; if (performance.now() - t0 < 2000) requestAnimationFrame(f); else res(n / ((performance.now() - t0) / 1000)); };
            requestAnimationFrame(f); })""")
        print(f"INFO frame rate with buildings, whole city in view (headless, software timing): {fps:.1f} fps")
        pg.wait_for_timeout(1500)
        pg.screenshot(path=os.path.join(SHOTS, "city_wide.png"))
        canvas = pg.locator("#view canvas").bounding_box()
        cx, cy = canvas["x"] + canvas["width"] * 0.52, canvas["y"] + canvas["height"] * 0.55
        pg.mouse.move(cx, cy)
        for _ in range(14):
            pg.mouse.wheel(0, -400)
            pg.wait_for_timeout(120)
        pg.wait_for_timeout(2500)
        pg.screenshot(path=os.path.join(SHOTS, "city_close.png"))
        pg.click("#basemap button[data-v=hill]"); pg.wait_for_timeout(800)
        check(pg.locator("#basemap button.on").get_attribute("data-v") == "hill", "switching to the hillshade works")
        pg.click("#basemap button[data-v=osm]"); pg.wait_for_timeout(800)
        pg.uncheck("#bldg"); pg.wait_for_timeout(500); pg.check("#bldg"); pg.wait_for_timeout(500)
        ex = pg.locator("#exag")
        ex.fill("6"); ex.dispatch_event("input"); pg.wait_for_timeout(1500)
        check(pg.inner_text("#exagVal") == "×6", "height slider still works with buildings (×6)")
        pg.wait_for_timeout(3000)
        check(any(u.endswith("/data/city/basemap_4k.jpg") for u in requested) and any(u.endswith("/data/city/basemap.jpg") for u in requested),
              "desktop: loads the 4096 px map first, then upgrades to the 8192 px map")
        check(not errors, f"no console errors ({errors[:3] or 'none'})")
        check(not external, f"no requests outside the local server ({external[:3] or 'none'})")
        # phone pass: touch screen, small viewport -> 4096 px map only, fewer 3D buildings
        ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
        mp = ctx.new_page()
        merr, mreq = [], []
        mp.on("console", lambda m: merr.append(m.text) if m.type == "error" else None)
        mp.on("pageerror", lambda e: merr.append(str(e)))
        mp.on("request", lambda r: mreq.append(r.url))
        mp.goto(f"http://127.0.0.1:{srv.server_port}/")
        mp.wait_for_function("document.getElementById('bldgNote').textContent.length > 40", timeout=240000)
        mp.wait_for_timeout(3000)
        check("On this device only the 40,000 largest" in mp.inner_text("#bldgNote"), "phone: only the 40,000 largest buildings are drawn, and the note says so")
        check(any(u.endswith("basemap_4k.jpg") for u in mreq) and not any(u.endswith("/data/city/basemap.jpg") for u in mreq),
              "phone: uses the 4096 px map and never downloads the 8 MB one")
        check(mp.locator("#basemap button.on").get_attribute("data-v") == "osm", "phone: the city map is shown")
        check(not merr, f"phone: no console errors ({merr[:3] or 'none'})")
        mp.screenshot(path=os.path.join(SHOTS, "city_phone.png"))
        ctx.close()
        b.close()
    srv.shutdown()
    if fails:
        sys.exit(f"{len(fails)} city check(s) failed")
    print("ALL CITY BROWSER CHECKS PASS")


if __name__ == "__main__":
    main()
