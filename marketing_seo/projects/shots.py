"""Screenshots of gamerquestfr.com for the Projets page (run on GitHub Actions)."""
import io
import sys
import urllib.request
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
OUT.mkdir(exist_ok=True)
SITE = "https://gamerquestfr.com"
SLIDES = [f"{SITE}/wp-content/uploads/2026/12/gamerquest-social-{i}-slide-0{i}-3.png" for i in (1, 2, 3)]

with sync_playwright() as pw:
    b = pw.chromium.launch()
    desk = b.new_page(viewport={"width": 1440, "height": 900})

    def shot(path, name, height=900, wait=2500):
        desk.goto(SITE + path, wait_until="domcontentloaded", timeout=60000)
        desk.wait_for_timeout(wait)
        desk.screenshot(path=str(OUT / name), clip={"x": 0, "y": 0, "width": 1440, "height": height})
        print("saved", name)

    shot("/", "gq-home.png", 560)
    shot("/category/tests/", "gq-tests.png")
    shot("/category/bons-plans/", "gq-deals.png")
    shot("/quiz/", "gq-quiz.png")
    shot("/avis-3094480-bad-cheese/", "gq-review.png")
    mob = b.new_page(**pw.devices["iPhone 13"])
    mob.goto(SITE + "/", wait_until="domcontentloaded", timeout=60000)
    mob.wait_for_timeout(2500)
    mob.screenshot(path=str(OUT / "gq-mobile.png"))
    print("saved gq-mobile.png")
    # the three carousel slides, side by side
    imgs = []
    for u in SLIDES:
        data = desk.request.get(u).body()
        imgs.append(Image.open(io.BytesIO(data)).convert("RGB").resize((540, 675)))
    strip = Image.new("RGB", (540 * 3 + 40, 675), "#ffffff")
    for i, im in enumerate(imgs):
        strip.paste(im, (i * 560, 0))
    strip.save(OUT / "gq-carousel.png")
    print("saved gq-carousel.png")
    b.close()
