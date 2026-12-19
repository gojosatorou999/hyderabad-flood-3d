"""Browser test for viewer/map.html (real 3D map; needs internet for the map tiles). Screenshots in docs/map/.

  .venv/Scripts/python scripts/browser_check_map.py
"""
import functools
import http.server
import io
import os
import sys
import threading

import numpy as np
from PIL import Image
from scipy.ndimage import binary_dilation, binary_erosion
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEWER = os.path.join(ROOT, "viewer")
SHOTS = os.path.join(ROOT, "docs", "map")
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def snap(pg):
    png = pg.screenshot(clip={"x": 420, "y": 0, "width": 950, "height": 850})   # map only, no panel
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(int)


def changed(a, b):
    return float((np.abs(a - b).max(axis=2) > 12).mean())


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=VIEWER))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.makedirs(SHOTS, exist_ok=True)
    errors, warns = [], []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: (errors if m.type == "error" else warns).append(m.text) if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{srv.server_port}/map.html")
        pg.wait_for_function("document.getElementById('stats').textContent.includes('Flooded')", timeout=180000)
        pg.wait_for_timeout(6000)
        check("Flooded" in pg.inner_text("#stats") and "not real floods" in pg.inner_text("#stats"), "map loaded with the flood layer and its caveat")
        check(pg.locator("#chips button").count() >= 10, f"quick place buttons ({pg.locator('#chips button').count()})")
        check(pg.locator("#placelist option").count() > 1000, f"place search lists {pg.locator('#placelist option').count()} names")
        pg.screenshot(path=os.path.join(SHOTS, "map_city.png"))
        # The water must repaint while the camera stays still (it once froze in MapLibre's terrain cache).
        first = snap(pg)
        pg.evaluate("() => { const s = document.getElementById('slider'); s.value = 0; s.dispatchEvent(new Event('input')); }")
        pg.wait_for_timeout(2500)
        start = snap(pg)
        check(changed(first, start) > 0.02, f"flood shows on first load and follows the time slider, camera still ({changed(first, start):.1%} of pixels)")
        pg.click("#mode button[data-v='peak']")
        pg.wait_for_timeout(2500)
        check(changed(start, snap(pg)) > 0.02, f"peak view repaints, camera still ({changed(start, snap(pg)):.1%} of pixels)")
        pg.fill("#place", "Malakpet"); pg.click("#fly")
        pg.wait_for_selector(".maplibregl-popup", timeout=20000)
        pg.wait_for_timeout(4000)
        pop = pg.inner_text(".maplibregl-popup-content")
        check("Area of Malakpet" in pop and "150 m model cell" in pop and "not observed" in pop and ("Water depth" in pop or "Lake" in pop), f"flying to Malakpet opens a depth popup ({pop.splitlines()[1][:60] if len(pop.splitlines()) > 1 else pop[:60]})")
        pg.screenshot(path=os.path.join(SHOTS, "map_malakpet.png"))
        pg.evaluate("() => { const s = document.getElementById('slider'); s.value = 0; s.dispatchEvent(new Event('input')); }")
        now = pg.inner_text(".maplibregl-popup-content")
        check("Deepest" in pop and "+00:00" in now, "an open popup follows the time slider")
        pg.click("#chips button[data-n='Banjara Hills']"); pg.wait_for_timeout(6500)
        pg.screenshot(path=os.path.join(SHOTS, "map_banjara_hills.png"))
        # Close up: precision label, cell edges, fading water, and water never tinting a roof.
        check(not pg.evaluate("floodMap.getLayer('cells') === undefined") and pg.is_visible("#closeHint")
              and "not street-level" in pg.inner_text("#maplabel"), "close up: the on-map label says the model can't resolve this")
        pg.click("#mode button[data-v='peak']")
        pg.evaluate("() => { document.querySelectorAll('.maplibregl-popup').forEach((e) => e.remove()); floodMap.jumpTo({center: [78.45691, 17.44223], zoom: 17, pitch: 45, bearing: 0}); }")
        pg.wait_for_function("floodMap.areTilesLoaded()", timeout=60000); pg.wait_for_timeout(5000)
        pg.screenshot(path=os.path.join(SHOTS, "map_close.png"))

        def shot(**vis):
            for layer, on in vis.items():
                pg.evaluate("([l, v]) => floodMap.setLayoutProperty(l, 'visibility', v)", [layer, "visible" if on else "none"])
            pg.wait_for_timeout(2500)
            return snap(pg)
        pg.evaluate("() => floodMap.getStyle().layers.filter((l) => l.type === 'symbol').forEach((l) => floodMap.setLayoutProperty(l.id, 'visibility', 'none'))")
        b3 = "building-3d"
        edges, plain = shot(cells=True), shot(cells=False)
        check(changed(edges, plain) > 0.002, f"close up: 150 m cell edges are drawn ({changed(edges, plain):.1%} of pixels)")
        wet_b, wet_nob = plain, shot(**{b3: False})
        dry_nob = shot(flood=False)
        dry_b = shot(**{b3: True})
        d = lambda x, y: np.abs(x - y).max(axis=2)
        roofs = d(dry_b, dry_nob) > 12          # pixels a building covers
        water = d(wet_nob, dry_nob) > 12        # pixels water covers once buildings are hidden
        both = roofs & water
        lined = shot(**{b3: False, "cells": True})              # dry, no buildings, cell edges only
        edge_px = binary_dilation(d(lined, dry_nob) > 12, iterations=6)
        rim = (water & ~binary_erosion(water))[130:790, 10:-60]  # clear of the labels and buttons
        near = float(edge_px[130:790, 10:-60][rim].mean()) if rim.any() else 0.0
        check(near > 0.9, f"close up: water squares line up with the cell edges ({near:.0%} of the water's outline)")
        check(both.sum() > 2000, f"close up: the test view has buildings standing in water ({both.sum()} pixels)")
        tint = float((d(wet_b, dry_b)[both] > 12).mean()) if both.any() else 1.0
        check(tint < 0.02, f"close up: water never colours a building ({tint:.1%} of those pixels change)")
        shot(**{b3: True, "flood": True, "cells": True})
        pg.click("#play"); pg.wait_for_timeout(1500); pg.click("#play")
        pg.uncheck("#bldg"); pg.wait_for_timeout(500); pg.check("#bldg")
        bad = [e for e in errors if "favicon" not in e]
        check(not bad, f"no console errors ({bad[:3] or 'none'})")
        if warns:
            print("INFO warnings:", warns[:3])
        stuck = b.new_page(viewport={"width": 1440, "height": 900})
        stuck.route("**/*.pbf", lambda r: None)       # never answered
        stuck.route("**/terrarium/**", lambda r: None)
        stuck.goto(f"http://127.0.0.1:{srv.server_port}/map.html")
        try:
            stuck.wait_for_function("document.getElementById('stats').textContent.includes('Flooded')", timeout=60000)
            loaded = True
        except Exception:
            loaded = False
        check(loaded, "stuck map tiles do not hold back the flood layer")
        stuck.close()
        down = b.new_page()
        down.route("**/tiles.openfreemap.org/**", lambda r: None)
        down.goto(f"http://127.0.0.1:{srv.server_port}/map.html")
        down.wait_for_timeout(18000)
        check("offline viewer" in down.inner_text("#status"), "map server down: the page says so and points to the offline viewer")
        down.close()
        ph = b.new_context(**p.devices["Pixel 7"]).new_page()
        ph.goto(f"http://127.0.0.1:{srv.server_port}/map.html")
        ph.wait_for_function("document.getElementById('stats').textContent.includes('Flooded')", timeout=180000)
        ph.wait_for_timeout(5000)
        box = ph.locator("#map").bounding_box()
        check(box["y"] == 0 and box["height"] > 300 and ph.is_visible("#maplabel"), "phone: map is at the top of the screen with the prototype label")
        ph.click("#chips button[data-n='Malakpet']")
        ph.wait_for_selector(".maplibregl-popup", timeout=20000); ph.wait_for_timeout(3000)
        st, cr = ph.locator("#stats").bounding_box(), ph.locator(".maplibregl-ctrl-attrib").bounding_box()
        check(st["y"] >= cr["y"] + cr["height"], "phone: the stats box does not cover the map credits")
        check(ph.locator("#map").bounding_box()["y"] == 0, "phone: map stays in view while picking a place")
        ph.screenshot(path=os.path.join(SHOTS, "map_phone.png"))
        b.close()
    srv.shutdown()
    if fails:
        sys.exit(f"{len(fails)} map check(s) failed")
    print("ALL MAP BROWSER CHECKS PASS")


if __name__ == "__main__":
    main()
