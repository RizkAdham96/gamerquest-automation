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


STYLE = """<style>
.ar-intro{color:var(--gris);font-size:1.05rem;margin:0 0 2rem}
.ar-grid .wp-block-post-template{gap:28px}
.ar-grid .wp-block-post{border:1px solid var(--ligne);border-radius:14px;overflow:hidden;background:#fff;display:flex;flex-direction:column;transition:transform .2s,box-shadow .2s}
.ar-grid .wp-block-post:hover{transform:translateY(-3px);box-shadow:0 10px 30px rgba(17,17,17,.08)}
.ar-grid .wp-block-post-featured-image{margin:0}
.ar-grid .wp-block-post-featured-image img{aspect-ratio:16/9;object-fit:cover;width:100%;display:block}
.ar-grid .ar-body{padding:18px 20px 22px}
.ar-grid .wp-block-post-terms{font-size:.75rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--turquoise-fonce);margin:0 0 6px}
.ar-grid .wp-block-post-terms a{text-decoration:none}
.ar-grid .wp-block-post-title{font-size:1.15rem;line-height:1.25;margin:0 0 8px}
.ar-grid .wp-block-post-title a{color:var(--encre);text-decoration:none}
.ar-grid .wp-block-post-excerpt{color:var(--gris);font-size:.95rem;margin:0}
.ar-grid .wp-block-post-excerpt__more-text{margin:8px 0 0}
.ar-grid .wp-block-post-excerpt__more-link{font-weight:700;text-decoration:none}
.ar-grid .wp-block-post-date{font-size:.8rem;color:var(--gris);margin-top:10px}
.ar-grid .wp-block-query-pagination{margin-top:2rem;font-weight:700}
@media(max-width:700px){.ar-grid .wp-block-post-template{grid-template-columns:1fr!important}}
</style>"""

ARTICLES = (
    "<!-- wp:html -->" + STYLE + "<!-- /wp:html -->\n"
    '<!-- wp:paragraph {"className":"ar-intro"} --><p class="ar-intro">Guides pratiques, '
    "calculs concrets et études de cas pour les commerces et artisans : Meta Ads, Google Ads, "
    "Google Business Profile, analytics et contenu.</p><!-- /wp:paragraph -->\n"
    '<!-- wp:query {"queryId":1,"query":{"perPage":12,"pages":0,"offset":0,"postType":"post",'
    '"order":"desc","orderBy":"date","inherit":false},"className":"ar-grid"} -->'
    '<div class="wp-block-query ar-grid">'
    '<!-- wp:post-template {"layout":{"type":"grid","columnCount":2}} -->'
    '<!-- wp:post-featured-image {"isLink":true,"aspectRatio":"16/9"} /-->'
    '<!-- wp:group {"className":"ar-body"} --><div class="wp-block-group ar-body">'
    '<!-- wp:post-terms {"term":"category"} /-->'
    '<!-- wp:post-title {"level":2,"isLink":true} /-->'
    '<!-- wp:post-excerpt {"moreText":"Lire l\'article →","excerptLength":24} /-->'
    '<!-- wp:post-date /-->'
    "</div><!-- /wp:group -->"
    "<!-- /wp:post-template -->"
    '<!-- wp:query-pagination --><!-- wp:query-pagination-previous {"label":"← Plus récents"} /-->'
    '<!-- wp:query-pagination-next {"label":"Plus anciens →"} /--><!-- /wp:query-pagination -->'
    "<!-- wp:query-no-results --><!-- wp:paragraph --><p>Les premiers articles arrivent très bientôt.</p>"
    "<!-- /wp:paragraph --><!-- /wp:query-no-results -->"
    "</div><!-- /wp:query -->"
)

MENU = [("Compétences", "/#services"), ("Réalisations", "/#realisations"), ("Articles", "/articles/"),
        ("À propos", "/#a-propos"), ("Contact", "/#contact")]


def articles_page(wp):
    site = "https://adhamrizk.com"
    found = wp.call("pages?slug=articles&status=publish,draft&context=edit")
    data = {"title": "Articles", "slug": "articles", "status": "publish", "content": ARTICLES,
            "excerpt": "Guides marketing pratiques pour commerces et artisans : Meta Ads, Google Ads, Google Business Profile."}
    page = wp.call(f"pages/{found[0]['id']}", data) if found else wp.call("pages", data)
    print("page", page["id"], page["link"])
    menus = wp.call("menus?per_page=20")
    menu = next((m for m in menus if m["name"] == "Menu principal"), None)
    if menu is None:
        menu = wp.call("menus", {"name": "Menu principal", "locations": ["primary"]})
        for i, (title, path) in enumerate(MENU, 1):
            wp.call("menu-items", {"title": title, "url": site + path, "menus": menu["id"],
                                   "menu_order": i, "status": "publish", "type": "custom"})
    else:
        wp.call(f"menus/{menu['id']}", {"locations": ["primary"]})
    print("menu", menu["id"], wp.call("menu-locations")["primary"]["menu"])


def projects_page(wp):
    import json
    from pathlib import Path
    from urllib.parse import urlencode
    root = Path(__file__).parent / "projects"
    html = (root / "page.html").read_text(encoding="utf-8")
    for img in sorted((root / "final").glob("*.jpg")):
        found = wp.call("media?" + urlencode({"search": img.stem, "per_page": 5}))
        hit = next((m for m in found if m.get("slug", "").startswith(img.stem)), None)
        if hit is None:
            hit = wp.call("media", img.read_bytes(), headers={"Content-Type": "image/jpeg",
                          "Content-Disposition": f'attachment; filename="{img.name}"'})
            wp.call(f"media/{hit['id']}", {"alt_text": img.stem.replace("-", " ")})
        html = html.replace("{{" + img.name + "}}", hit["source_url"])
        print("image", img.name, hit["source_url"])
    found = wp.call("pages?slug=projets&status=publish,draft&context=edit")
    data = {"title": "Projets", "slug": "projets", "status": "publish", "content": html,
            "excerpt": "Projets d'Adham Rizk : le lancement marketing du restaurant Wingy à Abidjan, et GamerQuest FR, un média gaming automatisé."}
    page = wp.call(f"pages/{found[0]['id']}", data) if found else wp.call("pages", data)
    print("page", page["id"], page["link"])
    menu = next(m for m in wp.call("menus?per_page=20") if m["name"] == "Menu principal")
    items = wp.call(f"menu-items?menus={menu['id']}&per_page=50")
    order = ["Compétences", "Réalisations", "Projets", "Articles", "À propos", "Contact"]
    if not any(i["title"]["rendered"] == "Projets" for i in items):
        wp.call("menu-items", {"title": "Projets", "url": "https://adhamrizk.com/projets/", "menus": menu["id"],
                               "status": "publish", "type": "custom", "menu_order": 3})
        items = wp.call(f"menu-items?menus={menu['id']}&per_page=50")
    for it in items:
        t = it["title"]["rendered"].replace("&#8217;", "'")
        if t in order:
            wp.call(f"menu-items/{it['id']}", {"menu_order": order.index(t) + 1})
    print("menu", [i["title"]["rendered"] for i in sorted(wp.call(f"menu-items?menus={menu['id']}&per_page=50"), key=lambda x: x["menu_order"])])


def _images(wp, html, root):
    from urllib.parse import urlencode
    for img in sorted((root / "final").glob("*.jpg")):
        if "{{" + img.name + "}}" not in html:
            continue
        found = wp.call("media?" + urlencode({"search": img.stem, "per_page": 5}))
        hit = next((m for m in found if m.get("slug", "").startswith(img.stem)), None)
        if hit is None:
            hit = wp.call("media", img.read_bytes(), headers={"Content-Type": "image/jpeg",
                          "Content-Disposition": f'attachment; filename="{img.name}"'})
        html = html.replace("{{" + img.name + "}}", hit["source_url"])
    return html


def _page(wp, slug, title, html, excerpt, parent=0):
    found = wp.call(f"pages?slug={slug}&status=publish,draft&context=edit" + (f"&parent={parent}" if parent else ""))
    data = {"title": title, "slug": slug, "status": "publish", "content": html, "excerpt": excerpt, "parent": parent}
    page = wp.call(f"pages/{found[0]['id']}", data) if found else wp.call("pages", data)
    print("page", page["id"], page["link"])
    return page


def projects_v2(wp):
    from pathlib import Path
    root = Path(__file__).parent / "projects"
    read = lambda n: _images(wp, (root / n).read_text(encoding="utf-8"), root)
    index = _page(wp, "projets", "Projets", read("index.html"),
                  "Projets d'Adham Rizk : Paris Bleu Parfums, le restaurant Wingy et GamerQuest FR, un média automatisé.")
    _page(wp, "paris-bleu", "Paris Bleu Parfums", read("paris-bleu.html"),
          "Étude de cas : le marketing de Paris Bleu Parfums, de la boutique en ligne au premier magasin à Châtelet.", parent=index["id"])
    _page(wp, "wingy", "Wingy", read("wingy.html"),
          "Étude de cas : le lancement marketing du restaurant Wingy à Abidjan.", parent=index["id"])
    _page(wp, "gamerquest", "GamerQuest FR", read("gamerquest.html"),
          "Projet GamerQuest FR : un média gaming automatisé, de la production de contenu à la diffusion.", parent=index["id"])


def menu_off(wp):
    for m in wp.call("menus?per_page=20"):
        wp.call(f"menus/{m['id']}", {"locations": []})
    print("menu unassigned")


def dump(wp):
    """Print every draft as plain text, for a human (or Claude) review."""
    import html as h
    import re
    for p in wp.call("posts?per_page=50&status=draft&context=edit"):
        text = re.sub(r"<script.*?</script>", "", p["content"]["raw"], flags=re.S)
        text = re.sub(r"</(p|h2|h3|li|tr)>", "\n", text)
        text = h.unescape(re.sub(r"<[^>]+>", " ", text))
        text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text))
        print(f"\n@@@@ POST {p['id']} | {h.unescape(p['title']['raw'])} | {p['slug']}\n{text.strip()}\n@@@@ END")


def publish(wp, ids):
    for i in ids.split(","):
        p = wp.call(f"posts/{int(i)}", {"status": "publish"})
        print("published", p["id"], p["link"])


if __name__ == "__main__":
    wp = WP()
    action = sys.argv[1] if len(sys.argv) > 1 else "inspect"
    if action == "edits":
        import json
        from pathlib import Path
        for pid, pairs in json.loads((Path(__file__).parent / "edits.json").read_text(encoding="utf-8")).items():
            raw = wp.call(f"posts/{pid}?context=edit")["content"]["raw"]
            for old, new in pairs:
                if old not in raw and old.replace("'", "&#x27;") in raw:
                    old, new = old.replace("'", "&#x27;"), new.replace("'", "&#x27;")
                if old in raw:
                    raw = raw.replace(old, new)
                else:
                    print("MISSING in", pid, ":", old[:70])
            wp.call(f"posts/{pid}", {"content": raw})
            print("edited", pid)
    elif action == "raw":
        import json
        for p in wp.call("posts?per_page=50&status=draft&context=edit"):
            print("RAWJSON " + json.dumps({"id": p["id"], "title": p["title"]["raw"], "content": p["content"]["raw"]}, ensure_ascii=False))
    elif action == "setcontent":
        from pathlib import Path
        import json
        tf = Path(__file__).parent / "fixed" / "titles.json"
        titles = json.loads(tf.read_text(encoding="utf-8")) if tf.exists() else {}
        for f in sorted((Path(__file__).parent / "fixed").glob("*.html")):
            pid = int(f.stem)
            data = {"content": f.read_text(encoding="utf-8"), "status": "publish"}
            if str(pid) in titles:
                data["title"] = titles[str(pid)]
            r = wp.call(f"posts/{pid}", data)
            print("published", pid, r["link"])
    elif action == "pages":
        for pg in wp.call("pages?per_page=50&status=publish,draft,trash,private&context=edit"):
            print("PAGE", pg["id"], pg["slug"], pg["status"], pg["link"], pg["modified"])
    elif action.startswith("grep:"):
        _, pid, word = action.split(":", 2)
        raw = wp.call(f"posts/{pid}?context=edit")["content"]["raw"]
        i = raw.find(word)
        print(repr(raw[max(0, i - 200): i + 300]) if i >= 0 else "not found")
    elif action.startswith("publish:"):
        publish(wp, action.split(":", 1)[1])
    else:
        {"inspect": inspect, "html": html, "articles-page": articles_page, "menu-off": menu_off,
         "dump": dump, "projects-page": projects_page, "projects-v2": projects_v2}[action](wp)
