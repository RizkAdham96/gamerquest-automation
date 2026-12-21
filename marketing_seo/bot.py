"""Write and publish marketing articles on adhamrizk.com.

One run = as many articles as the free quotas allow (ARTICLES_PER_RUN, default 2).
It stops cleanly when Groq's free daily limit is reached and tries again next run.

Article types, rotated:
  * companion - the written version of a video episode already published
                (series syllabus from the video bot, video link embedded)
  * guide     - answers a search French SME owners type into Google
  * case      - a worked example with numbers (clearly labelled as a scenario)

Every article: fresh facts from official sources (Tavily), a plan, sections written
one by one (stays under Groq's per-minute limit), checks (vous, no fabricated
numbers, no generic filler, length), a fix pass, a branded cover image, internal
links, then it goes live on WordPress and Adham gets the link on Telegram.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
STATE = HERE.parent / "state" / "marketing_seo.json"
VIDEO_BOT_RAW = "https://raw.githubusercontent.com/RizkAdham96/adham-channel-video-bot/main"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.getenv("SEO_GROQ_MODEL", "openai/gpt-oss-120b")
CATEGORIES = {"meta-ads": "Meta Ads", "google-ads": "Google Ads", "analytics": "Analytics",
              "content": "Création de contenu", "guide": "Guides", "case": "Cas pratiques"}
OFFICIAL = ["facebook.com", "meta.com", "google.com", "support.google.com", "developers.google.com",
            "thinkwithgoogle.com", "blog.google", "business.google.com", "instagram.com",
            "insee.fr", "cnil.fr", "bpifrance.fr", "entreprendre.service-public.fr"]
FORBIDDEN = [r"\btu\b", r"(?<!le |un |du |au |ce )\bton\b(?! (?:de|à|et|plus|direct|neutre|calme)\b)", r"\bta\b", r"\btes\b", r"\btoi\b",
             r"dans le monde (?:d'aujourd'hui|actuel)", r"à l'ère du numérique", r"il est important de noter",
             r"en conclusion,", r"n'hésitez pas", r"plongeons", r"dans cet article, nous allons"]


class QuotaReached(RuntimeError):
    pass


# ------------------------------------------------------------------ http

def http_json(url: str, data=None, headers: dict | None = None, method: str | None = None, timeout: int = 120):
    body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data
    hdrs = {"User-Agent": "adhamrizk-seo-bot", **({"Content-Type": "application/json"} if isinstance(data, (dict, list)) else {}),
            **(headers or {})}
    req = Request(url, data=body, headers=hdrs, method=method or ("POST" if body is not None else "GET"))
    with urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw.strip() else {}


def http_text(url: str) -> str:
    try:
        with urlopen(Request(url, headers={"User-Agent": "adhamrizk-seo-bot"}), timeout=30) as r:
            return r.read().decode("utf-8")
    except (HTTPError, URLError):
        return ""


# ------------------------------------------------------------------ groq

# Groq's free plan gives each model its own 200k tokens a day. The video bot
# and page monitor use gpt-oss-120b, so the articles write with the other
# models and only borrow 120b for the expert review (where it matters most).
# If a model's daily quota is used up, the next one in the chain takes over.
CHAINS = {
    "write": ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"],
    "light": ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
    "review": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
}
EXHAUSTED: set[str] = set()
USAGE: dict[str, int] = {}


def _payload(model: str, messages, max_tokens: int, json_mode: bool, effort: str) -> dict:
    p = {"model": model, "messages": messages, "temperature": 0.4, "max_tokens": max_tokens}
    if model.startswith("openai/gpt-oss"):
        p["reasoning_effort"] = effort
    if json_mode:
        p["response_format"] = {"type": "json_object"}
    return p


def groq(messages: list[dict], max_tokens: int = 3500, json_mode: bool = False, step: str = "write",
         effort: str = "low") -> str:
    for model in CHAINS[step]:
        if model in EXHAUSTED:
            continue
        payload = _payload(model, messages, max_tokens, json_mode, effort)
        for attempt in range(6):
            try:
                res = http_json(GROQ_URL, payload, {"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}, timeout=240)
                USAGE[model] = USAGE.get(model, 0) + int((res.get("usage") or {}).get("total_tokens", 0))
                text = res["choices"][0]["message"]["content"] or ""
                return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
            except HTTPError as exc:
                detail = exc.read().decode(errors="replace")
                if exc.code == 429 and re.search(r"tokens per day|requests per day|TPD|RPD", detail, re.I):
                    print(f"{model}: daily limit reached, switching model")
                    EXHAUSTED.add(model)
                    break
                if exc.code == 429:
                    wait = float(exc.headers.get("retry-after") or 30)
                    print(f"{model}: per-minute limit, waiting {wait:.0f}s")
                    time.sleep(min(wait + 2, 90))
                    continue
                if exc.code == 400 and "json_validate_failed" in detail and payload.get("max_tokens", 0) < 7000:
                    payload["max_tokens"] = int(payload["max_tokens"] * 1.8)
                    continue
                if exc.code in (400, 404) and "model" in detail.lower() and "not" in detail.lower():
                    print(f"{model}: unavailable, switching model")
                    EXHAUSTED.add(model)
                    break
                if exc.code >= 500:
                    time.sleep(20)
                    continue
                raise RuntimeError(f"groq {model} {exc.code}: {detail[:300]}") from exc
            except URLError:
                time.sleep(15)
    raise QuotaReached("every model in the chain is out of daily quota")


def groq_json(messages: list[dict], max_tokens: int = 3500, step: str = "write", effort: str = "low") -> dict:
    text = groq(messages, max_tokens, json_mode=True, step=step, effort=effort)
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}


# ------------------------------------------------------------------ brain + topics

def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {"done": {}, "runs": 0}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))


def shared_brain() -> str:
    parts = []
    for name, path in [("Améliorations validées par Adham", "brain/applied.md"),
                       ("Leçons tirées de ses refus", "brain/lessons.md")]:
        text = http_text(f"{VIDEO_BOT_RAW}/{path}")
        lines = [line for line in text.splitlines() if line.startswith("- ") and "[profil]" not in line]
        if lines:
            parts.append(f"{name} (valables aussi pour les articles quand elles portent sur le fond ou le ton) :\n"
                         + "\n".join(lines[-12:]))
    return "\n\n".join(parts)


def series() -> list[dict]:
    order = json.loads(http_text(f"{VIDEO_BOT_RAW}/series/order.json") or "[]")
    out = []
    for slug in order:
        try:
            out.append(json.loads(http_text(f"{VIDEO_BOT_RAW}/series/{slug}.json")))
        except ValueError:
            continue
    return out


def published_episodes() -> dict[str, dict]:
    try:
        log = json.loads(http_text(f"{VIDEO_BOT_RAW}/state/arm_log.json") or "[]")
    except ValueError:
        return {}
    return {r["topic_id"]: r for r in log if r.get("status") == "published" and "#" not in r.get("topic_id", "")}


def queue(state: dict) -> list[dict]:
    """Next articles to write, interleaved: companion, guide, case, guide, companion..."""
    done = {k: v for k, v in state["done"].items()
            if v.get("status") not in ("failed", "rewrite") or (v.get("status") == "failed" and v.get("tries", 1) >= 2)}
    rewrites = [t for t in (find_topic(k) for k, v in state["done"].items() if v.get("status") == "rewrite") if t]
    companions = []
    published = published_episodes()
    for s in series():
        for n, ep in enumerate(s.get("episodes", []), 1):
            tid = f"{s['slug']}-{n:02d}"
            if tid in published and f"companion:{tid}" not in done:
                companions.append({"kind": "companion", "id": f"companion:{tid}", "category": s["slug"],
                                   "series": s.get("name", ""), "label": f"Épisode {n}/{len(s['episodes'])}",
                                   "episode": ep, "video": published[tid].get("permalink", "")})
    seeds = json.loads((HERE / "topics.json").read_text(encoding="utf-8"))
    guides = [{"kind": "guide", "id": f"guide:{slug(g['q'])}", "category": "guide", **g}
              for g in seeds["guides"] if f"guide:{slug(g['q'])}" not in done]
    cases = [{"kind": "case", "id": f"case:{slug(c['title'])}", "category": "case", **c}
             for c in seeds["cases"] if f"case:{slug(c['title'])}" not in done]
    pattern = ["companion", "guide", "case", "guide"]
    pools = {"companion": companions, "guide": guides, "case": cases}
    out, i = rewrites[:], state.get("runs", 0)
    taken = {t["id"] for t in out}
    for pool in pools.values():
        pool[:] = [t for t in pool if t["id"] not in taken]
    while any(pools.values()) and len(out) < 10:
        kind = pattern[i % len(pattern)]
        i += 1
        if pools[kind]:
            out.append(pools[kind].pop(0))
    return out


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:70]


# ------------------------------------------------------------------ research

def research(topic: dict) -> tuple[str, list[dict]]:
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key:
        return "", []
    q = topic.get("q") or topic.get("title") or topic.get("episode", {}).get("title", "")
    queries = [f"{q} 2026", f"{q} documentation officielle"]
    facts, sources = [], []
    for query in queries:
        try:
            res = http_json("https://api.tavily.com/search", {"api_key": key, "query": query, "max_results": 4,
                                                              "search_depth": "basic", "include_domains": OFFICIAL})
        except (HTTPError, URLError) as exc:
            print(f"tavily: {exc}")
            continue
        for r in res.get("results", []):
            if r["url"] in {s["url"] for s in sources}:
                continue
            sources.append({"title": r.get("title", ""), "url": r["url"]})
            facts.append(f"[{len(sources)}] {r.get('title')} ({r['url']}) : {r.get('content', '')[:700]}")
    return relevant(topic, facts, sources)


def relevant(topic: dict, facts: list[str], sources: list[dict]) -> tuple[str, list[dict]]:
    """Keep only the sources that really are about the article's subject."""
    if not sources:
        return "", []
    data = groq_json([
        {"role": "system", "content": "Réponds uniquement en JSON."},
        {"role": "user", "content": (
            f"Sujet de l'article : {brief(topic)[:800]}\n\nRésultats de recherche :\n" + "\n".join(f[:400] for f in facts)
            + "\n\nGarde seulement les résultats qui parlent directement du sujet et viennent d'une page officielle "
              "fiable (documentation, aide, étude). {\"garder\": [numéros]}")}], 2500, step="light")
    keep = [n for n in data.get("garder", []) if isinstance(n, int) and 1 <= n <= len(sources)]
    kept_sources = [sources[n - 1] for n in keep]
    kept_facts = [re.sub(r"^\[\d+\]", f"[{i}]", facts[n - 1]) for i, n in enumerate(keep, 1)]
    print(f"sources kept: {len(kept_sources)}/{len(sources)}")
    return "\n".join(kept_facts), kept_sources


# ------------------------------------------------------------------ writing

VOICE = ("Tu écris pour adhamrizk.com, le site d'Adham Rizk, consultant en marketing digital pour les PME "
         "françaises (surtout restaurants et entreprises de rénovation). Lecteur : un dirigeant de PME, pas un "
         "marketeur. Règles : vouvoiement ; niveau expert mais expliqué simplement ; méthodes concrètes que les "
         "professionnels utilisent vraiment ; chaque conseil doit échouer au test du remplacement (une phrase "
         "vraie pour n'importe quel site est interdite) ; montre les calculs étape par étape avec des chiffres ; "
         "aucun chiffre de marché inventé : tout chiffre factuel vient du contenu fourni ou des sources, sinon "
         "c'est un exemple de calcul présenté comme tel (« exemple : avec un ticket moyen de 25 € ») ; jamais de "
         "faux témoignage, de faux client ni de résultat garanti ; pas de remplissage ni de formules creuses. "
         "HTML simple uniquement : <h2>, <h3>, <p>, <ul>, <ol>, <li>, <strong>, <table>, <thead>, <tbody>, <tr>, "
         "<th>, <td>, <blockquote>. Pas de <h1>, pas de markdown.")


def brief(topic: dict) -> str:
    if topic["kind"] == "companion":
        ep = topic["episode"]
        return (f"Article compagnon de la vidéo « {ep['title']} » ({topic['series']}, {topic['label']}). "
                f"Objectif de l'épisode : {ep.get('goal', '')}\nPoints du cours (source de vérité) :\n- "
                + "\n- ".join(ep.get("points", [])) + f"\nExemple du cours : {ep.get('example', '')}\n"
                "L'article développe la vidéo en tutoriel écrit complet, pas une transcription.")
    if topic["kind"] == "guide":
        return (f"Guide qui répond à la recherche Google « {topic['q']} ». Angle : {topic['angle']}. "
                "La réponse directe arrive dans les 2 premiers paragraphes, puis la méthode détaillée.")
    return (f"Cas pratique chiffré : « {topic['title']} ». Angle : {topic['angle']}. C'est un SCÉNARIO "
            "d'exemple construit pour l'article, pas un vrai client : dites-le dès l'introduction "
            "(« prenons l'exemple d'un… »). Hypothèses chiffrées explicites, calcul pas à pas, décisions.")


def plan(topic: dict, facts: str, brain: str) -> dict:
    return groq_json([
        {"role": "system", "content": VOICE + " Réponds uniquement en JSON."},
        {"role": "user", "content": (
            f"{brief(topic)}\n\nSOURCES OFFICIELLES RÉCENTES :\n{facts or '(aucune, n’affirmez rien de daté)'}\n\n"
            f"MÉMOIRE DE L'ÉQUIPE :\n{brain or '(vide)'}\n\n"
            "Donne le plan de l'article : {\"title\": \"titre SEO ≤ 62 caractères avec le mot-clé au début\", "
            "\"slug\": \"slug-court\", \"keyword\": \"mot-clé principal\", "
            "\"meta\": \"meta description ≤ 155 caractères avec un bénéfice concret\", "
            "\"intro_points\": [\"…\"], \"sections\": [{\"h2\": \"…\", \"points\": [\"…\"], \"calcul\": true|false}], "
            "\"faq\": [{\"q\": \"question réelle d'un dirigeant\", \"a_points\": \"…\"}], "
            "\"tags\": [\"3 à 5 tags\"]}. 5 à 7 sections, 3 à 4 questions de FAQ.")}], 3500)


def write_section(topic: dict, outline: dict, section: dict, facts: str, previous: str) -> str:
    return groq([
        {"role": "system", "content": VOICE},
        {"role": "user", "content": (
            f"{brief(topic)}\n\nTitre de l'article : {outline.get('title')}\n"
            f"Plan complet : {json.dumps([s['h2'] for s in outline.get('sections', [])], ensure_ascii=False)}\n"
            f"Déjà écrit (fin) : …{previous[-1200:]}\n\nSOURCES :\n{facts[:4000] or '(aucune)'}\n\n"
            f"Écris uniquement la section « {section['h2']} » en HTML (commence par <h2>{html.escape(section['h2'])}</h2>), "
            f"220 à 380 mots. Points à couvrir : {json.dumps(section.get('points', []), ensure_ascii=False)}. "
            + ("Inclus un calcul pas à pas (tableau ou liste numérotée) avec un résultat clair. " if section.get("calcul") else "")
            + "Ajoute le numéro d'une source entre crochets, ex. [2], UNIQUEMENT après une phrase qui reprend un fait "
            "écrit dans cette source ; jamais après un chiffre d'exemple ou un calcul. Reste cohérent avec les "
            "hypothèses déjà posées dans la partie déjà écrite (mêmes chiffres, mêmes définitions).")}], 2600)


def write_intro_faq(topic: dict, outline: dict, facts: str) -> tuple[str, str]:
    data = groq_json([
        {"role": "system", "content": VOICE + " Réponds uniquement en JSON."},
        {"role": "user", "content": (
            f"{brief(topic)}\nTitre : {outline.get('title')}\nPoints d'intro : {outline.get('intro_points')}\n"
            f"FAQ : {json.dumps(outline.get('faq', []), ensure_ascii=False)}\nSOURCES :\n{facts[:2500]}\n\n"
            "{\"intro\": \"2 paragraphes HTML <p> : la réponse directe d'abord, puis ce que le lecteur saura faire\", "
            "\"faq\": [{\"q\": \"…\", \"a\": \"réponse de 40 à 80 mots, texte simple\"}], "
            "\"conclusion\": \"1 paragraphe <p> : la première action à faire cette semaine\"}")}], 3000)
    faq = data.get("faq") or []
    faq_html = "<h2>Questions fréquentes</h2>" + "".join(
        f"<h3>{html.escape(f['q'])}</h3><p>{html.escape(f['a'])}</p>" for f in faq if f.get("q") and f.get("a"))
    return data.get("intro", ""), faq_html + data.get("conclusion", ""), faq


# ------------------------------------------------------------------ checks

def text_of(body: str) -> str:
    return re.sub(r"<[^>]+>", " ", body)


def check(body: str, topic: dict, facts: str) -> list[str]:
    problems = []
    plain = text_of(body)
    words = len(plain.split())
    if words < 1100:
        problems.append(f"trop court ({words} mots, minimum 1 100)")
    for pat in FORBIDDEN:
        hit = re.search(pat, plain, re.I)
        if hit:
            problems.append(f"formulation interdite : « {hit.group(0)} »")
    if topic["kind"] == "case" and not re.search(r"exemple|scénario|prenons", plain[:1500], re.I):
        problems.append("le cas pratique n'est pas présenté comme un exemple dès l'introduction")
    # percentages / market stats that are not in the sources nor framed as an example
    # (a case study is one declared scenario: its figures are hypotheses, checked by review())
    if topic["kind"] == "case":
        return problems[:8]
    source_text = facts + json.dumps(topic, ensure_ascii=False)
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s?%", plain):
        around = plain[max(0, m.start() - 120): m.end() + 40].lower()
        computed = re.search(r"(soit|=|÷|×|\bx\b|divis|multipli|marge de|représente)\s*[^.]{0,40}$", plain[max(0, m.start() - 50): m.start()], re.I)
        if m.group(1) not in source_text and not computed and not re.search(r"exemple|ex\.|hypoth|supposons|si votre|si vous|imaginons|disons|prenons|calcul|visez|cible", around):
            problems.append(f"statistique non sourcée : « {plain[max(0, m.start() - 60): m.end()].strip()} »")
    return problems[:8]


def review(body: str, topic: dict, facts: str) -> list[str]:
    """A second reader checks every calculation, the logic of each derived number,
    the citations and the consistency between sections."""
    data = groq_json([
        {"role": "system", "content": "Tu es un relecteur expert en marketing et en mathématiques financières. "
                                      "Tu es exigeant : un dirigeant va prendre des décisions avec ces chiffres. "
                                      "Réponds uniquement en JSON."},
        {"role": "user", "content": (
            f"Contenu de référence : {brief(topic)}\n\nSOURCES :\n{facts[:2500] or '(aucune)'}\n\n"
            f"ARTICLE (texte) :\n{text_of(body)[:11000]}\n\n"
            "Liste les ERREURS BLOQUANTES seulement : calcul faux ; raisonnement faux (un indicateur dérivé qui "
            "n'a pas de sens, une unité incohérente, une conclusion que le calcul ne permet pas) ; chiffre présenté "
            "comme un fait sans venir du contenu ou des sources ; citation [n] placée après un chiffre qui n'est pas "
            "dans la source n ; hypothèses contradictoires entre deux sections ; conseil faux ou dépassé. "
            "Ignore le style. {\"erreurs\": [{\"extrait\": \"…\", \"probleme\": \"…\", \"correction\": \"…\"}]}")}],
        3000, step="review", effort="medium")
    return [f"« {e.get('extrait', '')[:120]} » : {e.get('probleme', '')} → {e.get('correction', '')}"
            for e in data.get("erreurs") or []][:8]


def split_tail(body: str) -> tuple[str, str]:
    m = re.search(r"<h2>(À lire aussi|Sources)</h2>|<p><strong>Vous voulez ces méthodes", body)
    return (body[:m.start()], body[m.start():]) if m else (body, "")


def fix(body: str, problems: list[str], facts: str) -> str:
    main, tail = split_tail(body)
    fixed = _fix(main, problems, facts)
    fixed = re.sub(r"^```(?:html)?\s*|\s*```$", "", fixed.strip())
    if len(text_of(fixed).split()) < 0.8 * len(text_of(main).split()):
        print("fix answer looks truncated, kept the previous version")
        return body
    return fixed + "\n" + tail


def _fix(body: str, problems: list[str], facts: str) -> str:
    return groq([
        {"role": "system", "content": VOICE},
        {"role": "user", "content": (
            "Corrige ce HTML d'article pour régler ces problèmes, sans changer le reste. Quand une affirmation ne "
            "peut pas être prouvée par les sources, SUPPRIME-la (avec sa citation) plutôt que de la reformuler. "
            "Supprime ou reformule en exemple toute statistique non sourcée.\nProblèmes :\n- " + "\n- ".join(problems)
            + f"\n\nSOURCES :\n{facts[:2500]}\n\nARTICLE :\n{body[:20000]}\n\nRends l'article HTML complet corrigé.")}],
        9000)


# ------------------------------------------------------------------ cover image

def cover(title: str, label: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    W, H = 1200, 630
    im = Image.new("RGB", (W, H), "#111111")
    d = ImageDraw.Draw(im)
    def font(size, bold=True):
        for p in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
            if Path(p).exists():
                return ImageFont.truetype(p, size)
        return ImageFont.load_default()
    d.rectangle((0, 0, 18, H), fill="#00A7C8")
    d.text((70, 60), label.upper(), font=font(30), fill="#00A7C8")
    words, lines, line = title.split(), [], ""
    f = font(60)
    for w in words:
        test = f"{line} {w}".strip()
        if d.textlength(test, font=f) > W - 140:
            lines.append(line)
            line = w
        else:
            line = test
    lines.append(line)
    y = 150
    for ln in lines[:4]:
        d.text((70, y), ln, font=f, fill="#FFFFFF")
        y += 78
    d.text((70, H - 80), "adhamrizk.com · Marketing digital pour les PME", font=font(26, False), fill="#E8F9FC")
    buf = BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ------------------------------------------------------------------ wordpress

class WP:
    def __init__(self):
        self.base = os.environ.get("ADHAM_WP_URL", "https://adhamrizk.com").rstrip("/") + "/wp-json/wp/v2"
        auth = f"{os.environ['ADHAM_WP_USER']}:{os.environ['ADHAM_WP_APP_PASSWORD'].replace(' ', '')}"
        self.headers = {"Authorization": "Basic " + base64.b64encode(auth.encode()).decode()}

    def call(self, path: str, data=None, method=None, headers=None):
        return http_json(f"{self.base}/{path}", data, {**self.headers, **(headers or {})}, method)

    def term(self, kind: str, name: str) -> int:
        found = self.call(f"{kind}?{urlencode({'search': name, 'per_page': 20})}")
        for t in found:
            if html.unescape(t["name"]).lower() == name.lower():
                return t["id"]
        return self.call(kind, {"name": name})["id"]

    def media(self, png: bytes, filename: str, alt: str) -> int:
        m = self.call("media", png, headers={"Content-Type": "image/png",
                                             "Content-Disposition": f'attachment; filename="{filename}"'})
        self.call(f"media/{m['id']}", {"alt_text": alt})
        return m["id"]

    def related(self, keyword: str, limit: int = 3) -> list[dict]:
        try:
            posts = self.call(f"posts?{urlencode({'search': keyword.split()[0], 'per_page': limit, '_fields': 'link,title'})}")
        except HTTPError:
            return []
        return [{"url": p["link"], "title": html.unescape(p["title"]["rendered"])} for p in posts]

    def publish(self, **post) -> dict:
        return self.call("posts", post)


# ------------------------------------------------------------------ assembly

def assemble(topic: dict, outline: dict, intro: str, sections: list[str], tail: str, faq: list,
             sources: list[dict], related: list[dict]) -> str:
    parts = [intro]
    if topic["kind"] == "companion" and topic.get("video"):
        parts.append(f'<p><strong>La vidéo de cet épisode :</strong> <a href="{topic["video"]}">regarder sur Instagram</a>.</p>')
    parts += sections
    if related:
        parts.append("<h2>À lire aussi</h2><ul>" + "".join(
            f'<li><a href="{r["url"]}">{html.escape(r["title"])}</a></li>' for r in related) + "</ul>")
    parts.append(tail)
    parts.append('<p><strong>Vous voulez ces méthodes appliquées à votre entreprise ?</strong> Un épisode chaque jour '
                 'sur Instagram : <a href="https://www.instagram.com/adhamrizkmarketing/">@adhamrizkmarketing</a>.</p>')
    if sources:
        parts.append("<h2>Sources</h2><ol>" + "".join(
            f'<li><a href="{s["url"]}" rel="nofollow noopener" target="_blank">{html.escape(s["title"] or s["url"])}</a></li>'
            for s in sources) + "</ol>")
    if faq:
        schema = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": f["a"]}}
            for f in faq if f.get("q") and f.get("a")]}
        parts.append('<!-- wp:html --><script type="application/ld+json">' + json.dumps(schema, ensure_ascii=False)
                     + "</script><!-- /wp:html -->")
    body = "\n".join(p for p in parts if p)
    return re.sub(r"\[(\d+)\]", lambda m: f'<sup>[{m.group(1)}]</sup>' if int(m.group(1)) <= len(sources) else "", body)


def make_article(topic: dict, wp: WP | None, brain: str) -> dict:
    facts, sources = research(topic)
    outline = plan(topic, facts, brain)
    if not outline.get("sections"):
        raise RuntimeError("no plan")
    sections, written = [], ""
    for section in outline["sections"][:7]:
        chunk = write_section(topic, outline, section, facts, written)
        sections.append(chunk)
        written += chunk
    intro, tail, faq = write_intro_faq(topic, outline, facts)
    related = wp.related(outline.get("keyword", "")) if wp else []
    body = assemble(topic, outline, intro, sections, tail, faq, sources, related)
    remaining = check(body, topic, facts) + review(body, topic, facts)
    for _ in range(2):  # up to two correction rounds, each re-reviewed
        if not remaining:
            break
        print("fixing:", remaining)
        body = fix(body, remaining, facts)
        remaining = check(body, topic, facts) + review(body, topic, facts)
    if remaining:
        print("still wrong after the fix:", remaining)
    return {"outline": outline, "body": body, "sources": sources, "doubts": remaining}


def find_topic(tid: str) -> dict | None:
    kind, _, key = tid.partition(":")
    if kind == "companion":
        for srs in series():
            for n, ep in enumerate(srs.get("episodes", []), 1):
                if f"{srs['slug']}-{n:02d}" == key:
                    return {"kind": "companion", "id": tid, "category": srs["slug"], "series": srs.get("name", ""),
                            "label": f"Épisode {n}/{len(srs['episodes'])}", "episode": ep}
        return None
    seeds = json.loads((HERE / "topics.json").read_text(encoding="utf-8"))
    for item in seeds["guides" if kind == "guide" else "cases"]:
        if slug(item.get("q") or item.get("title", "")) == key:
            return {"kind": kind, "id": tid, "category": kind, **item}
    return None


def rescue(state: dict, wp: WP) -> bool:
    """Re-check the oldest draft (fresh sources, review, up to 2 fixes) and publish it when clean.
    Each draft gets 2 rescue tries; after that it waits for Adham in WordPress."""
    drafts = [(k, v) for k, v in state["done"].items() if v.get("status") == "draft" and v.get("rescues", 0) < 2]
    if not drafts:
        return False
    tid, entry = min(drafts, key=lambda kv: kv[1].get("at", ""))
    topic = find_topic(tid)
    post = wp.call(f"posts/{entry['id']}?context=edit")
    if not topic or post.get("status") != "draft":
        entry["status"] = "published" if post.get("status") == "publish" else entry["status"]
        entry["rescues"] = 2
        return False
    if "<h2>Sources</h2>" not in post["content"]["raw"]:
        print(f"draft {tid} was cut short, queued for a full rewrite")
        entry["status"] = "rewrite"
        save_state(state)
        return False
    print(f"rescuing draft {tid} (post {entry['id']})")
    facts, _ = research(topic)
    body = post["content"]["raw"]
    remaining = check(body, topic, facts) + review(body, topic, facts)
    for _ in range(2):
        if not remaining:
            break
        print("fixing:", remaining)
        body = fix(body, remaining, facts)
        remaining = check(body, topic, facts) + review(body, topic, facts)
    entry["rescues"] = entry.get("rescues", 0) + 1
    title = html.unescape(post["title"]["raw"])
    if remaining:
        wp.call(f"posts/{entry['id']}", {"content": body})
        print("still doubtful:", remaining)
        if entry["rescues"] >= 2:
            notify("⚠️ Brouillon toujours bloqué après 2 relectures, à regarder toi-même :\n- "
                   + "\n- ".join(remaining[:3]) + f"\n\n{title}\n"
                   f"{os.environ.get('ADHAM_WP_URL', 'https://adhamrizk.com').rstrip('/')}/wp-admin/post.php?post={entry['id']}&action=edit")
        save_state(state)
        return True
    done = wp.call(f"posts/{entry['id']}", {"content": body, "status": "publish"})
    entry.update(status="published", url=done.get("link"))
    save_state(state)
    notify(f"📝 Brouillon corrigé et publié sur adhamrizk.com\n\n{title}\n{done.get('link')}\n\n"
           f"Tous les articles : https://adhamrizk.com/articles/")
    return True


def notify(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    try:
        chat = json.loads(http_text(f"{VIDEO_BOT_RAW}/state/arm_tg.json") or "{}").get("chat_id")
    except ValueError:
        chat = None
    if token and chat:
        try:
            http_json(f"https://api.telegram.org/bot{token}/sendMessage",
                      {"chat_id": chat, "text": text[:4000], "disable_web_page_preview": False})
        except (HTTPError, URLError) as exc:
            print(f"telegram: {exc}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max", type=int, default=int(os.getenv("ARTICLES_PER_RUN", "2")))
    args = ap.parse_args()
    state = load_state()
    brain = shared_brain()
    wp = None if args.dry_run else WP()
    made = 0
    if wp and os.getenv("ARTICLES_RESCUE", "1") != "0":
        try:
            rescue(state, wp)
        except QuotaReached as exc:
            print(f"Groq free daily limit reached during rescue: {exc}")
            save_state(state)
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"rescue skipped: {exc}")
    for topic in queue(state)[: args.max]:
        print(f"writing {topic['id']}")
        try:
            art = make_article(topic, wp, brain)
        except QuotaReached as exc:
            print(f"Groq free daily limit reached, stopping: {exc}")
            break
        except Exception as exc:  # one bad article must not stop the run
            print(f"skipped {topic['id']}: {exc}")
            tries = state["done"].get(topic["id"], {}).get("tries", 0) + 1
            state["done"][topic["id"]] = {"status": "failed", "tries": tries, "error": str(exc)[:200],
                                          "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            continue
        o = art["outline"]
        if args.dry_run:
            out = HERE.parent / "drafts" / f"{slug(o['title'])}.html"
            out.parent.mkdir(exist_ok=True)
            out.write_text(f"<h1>{html.escape(o['title'])}</h1>\n{art['body']}", encoding="utf-8")
            print(f"dry run saved {out}")
            print("DOUBTS:", art["doubts"])
            print("=== ARTICLE ===\n" + o["title"] + "\n" + o.get("meta", "") + "\n" + re.sub(r"\n{2,}", "\n", re.sub(r"<[^>]+>", "\n", art["body"])) + "\n=== END ===")
            made += 1
            continue
        label = CATEGORIES.get(topic["category"], "Guides")
        media_id = wp.media(cover(o["title"], label), f"{slug(o['title'])}.png", o["title"])
        status = "draft" if art["doubts"] else "publish"
        old = state["done"].get(topic["id"], {})
        target = f"posts/{old['id']}" if old.get("status") == "rewrite" and old.get("id") else "posts"
        post = wp.call(target, dict(title=o["title"], slug=slug(o.get("slug") or o["title"]), content=art["body"],
                          excerpt=o.get("meta", ""), status=status, featured_media=media_id,
                          categories=[wp.term("categories", label)],
                          tags=[wp.term("tags", t) for t in (o.get("tags") or [])[:5]]))
        state["done"][topic["id"]] = {"status": "published" if status == "publish" else "draft", "url": post.get("link"),
                                      "id": post.get("id"), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        save_state(state)
        head = ("📝 Nouvel article publié sur adhamrizk.com (tous les articles : https://adhamrizk.com/articles/)"
                if status == "publish" else
                "⚠️ Article gardé en BROUILLON (le bot le relira et le publiera à la prochaine passe s'il est propre). Doutes :\n- " + "\n- ".join(art["doubts"][:3]))
        notify(f"{head}\n\n{o['title']}\n{post.get('link')}\n\n"
               f"Modifier ou dépublier : {os.environ.get('ADHAM_WP_URL', 'https://adhamrizk.com').rstrip('/')}"
               f"/wp-admin/post.php?post={post.get('id')}&action=edit")
        made += 1
    state["runs"] = state.get("runs", 0) + 1
    save_state(state)
    print(f"articles this run: {made}; tokens used per model: {USAGE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
