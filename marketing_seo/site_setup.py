"""One-off site setup for adhamrizk.com, run from GitHub Actions with the bot's
WordPress app password: inspect the site, create the Articles page, link it."""
import json
import sys

from marketing_seo.bot import WP


def get(wp, path):
    try:
        return wp.call(path)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)[:200]}


def inspect(wp):
    theme = get(wp, "themes?status=active")
    info = {
        "theme": [{k: t.get(k) for k in ("stylesheet", "template", "version")} | {"supports": {k: v for k, v in (t.get("theme_supports") or {}).items() if k in ("menus", "block-templates", "editor-styles", "post-thumbnails")}} for t in theme] if isinstance(theme, list) else theme,
        "menu_locations": get(wp, "menu-locations"),
        "menus": get(wp, "menus?per_page=20"),
        "pages": [{"id": p["id"], "slug": p["slug"], "status": p["status"], "template": p.get("template")} for p in get(wp, "pages?per_page=50&status=publish,draft&context=edit") or []] if True else None,
        "settings": {k: v for k, v in (get(wp, "settings") or {}).items() if k in ("show_on_front", "page_on_front", "page_for_posts", "posts_per_page", "permalink_structure")},
        "posts": [{"id": p["id"], "status": p["status"], "title": p["title"]["raw"][:60]} for p in get(wp, "posts?per_page=30&status=publish,draft&context=edit")],
        "templates": [t.get("slug") for t in get(wp, "templates?per_page=50")] if isinstance(get(wp, "templates?per_page=50"), list) else "n/a",
    }
    print(json.dumps(info, ensure_ascii=False, indent=1))


def html(wp):
    import re
    import urllib.request
    for url in ("https://adhamrizk.com/", "https://adhamrizk.com/mentions-legales/", "https://adhamrizk.com/?s=meta"):
        t = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read().decode("utf-8", "replace")
        print("=====", url, len(t))
        for m in re.finditer(r"<(header|nav)[^>]*>.*?</\1>", t, re.S):
            print(m.group(0)[:2500])
        m = re.search(r"<main.*?</main>", t, re.S)
        print("MAIN:", (m.group(0) if m else t[-3000:])[:2500])
        print("CSS:", re.findall(r"<link[^>]+stylesheet[^>]+>", t)[:8])
        print("BODYCLASS:", re.findall(r"<body[^>]*>", t))


if __name__ == "__main__":
    wp = WP()
    {"inspect": inspect, "html": html}[sys.argv[1] if len(sys.argv) > 1 else "inspect"](wp)
