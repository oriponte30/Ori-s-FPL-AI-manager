"""Screenshot helper: python shot.py <out.png> [width] [height] [click-text ...]"""
import sys
from playwright.sync_api import sync_playwright
out = sys.argv[1]
w = int(sys.argv[2]) if len(sys.argv) > 2 else 1400
h = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
clicks = sys.argv[4:]
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": w, "height": h})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    SHIRT = b"<svg xmlns='http://www.w3.org/2000/svg' width='66' height='66' viewBox='0 0 66 66'><path d='M18 6l-14 10 7 11 7-4v33h28V23l7 4 7-11L48 6c-3 6-8 8-15 8s-12-2-15-8z' fill='#c0392b' stroke='#fff' stroke-width='2'/></svg>"
    FACE = b"<svg xmlns='http://www.w3.org/2000/svg' width='110' height='140'><rect width='110' height='140' fill='none'/><circle cx='55' cy='55' r='28' fill='#d9a77c'/><path d='M8 140c2-45 25-60 47-60s45 15 47 60z' fill='#2c3e50'/></svg>"
    pg.route("**/shirts/**", lambda r: r.fulfill(status=200, content_type="image/svg+xml", body=SHIRT))
    pg.route("**/photos/players/**", lambda r: r.fulfill(status=200, content_type="image/svg+xml", body=FACE) if "premierleague26" not in r.request.url else r.fulfill(status=404, body=b""))
    pg.goto("http://localhost:8601"); pg.wait_for_selector("text=Gameweek", timeout=60000); pg.wait_for_timeout(2000)
    for c in clicks:
        pg.get_by_text(c, exact=False).first.click(); pg.wait_for_timeout(2500)
    pg.screenshot(path=out, full_page=True)
    print("page errors:", errs[:3])
    b.close()
