"""Screenshots of the public Paris Bleu Parfums sites for the Projets page (run on GitHub Actions)."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
OUT.mkdir(exist_ok=True)
# non-essential cookies are always declined
REFUSE = ["Refuser", "Tout refuser", "Refuzare", "Decline"]
SHOTS = [
    ("https://paris-bleu.fr/fr-fr", "pb-fr.png", 900),
    ("https://www.parisbleu.ro/", "pb-ro.png", 900),
    ("https://paris-bleu.fr/fr-fr/pages/our-story", "pb-histoire.png", 700),
    ("https://paris-bleu.fr/fr-fr/pages/mentions-legales", "pb-mentions.png", 900),
    ("https://paris-bleu.fr/fr-fr/collections/all", "pb-catalogue.png", 900),
]

with sync_playwright() as pw:
    b = pw.chromium.launch()
    for url, name, height in SHOTS:
        ctx = b.new_context(viewport={"width": 1440, "height": height}, locale="ro-RO" if ".ro" in url else "fr-FR")
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="load", timeout=60000)
            page.wait_for_timeout(5000)
            for label in REFUSE:
                btn = page.get_by_role("button", name=label, exact=True)
                if btn.count() and btn.first.is_visible():
                    btn.first.click(timeout=3000)
                    break
            page.wait_for_timeout(1500)
            page.keyboard.press("Escape")
            page.wait_for_timeout(1000)
            page.screenshot(path=str(OUT / name))
            print("saved", name, page.url)
        except Exception as e:  # noqa: BLE001
            print("failed", name, e)
        ctx.close()
    b.close()
