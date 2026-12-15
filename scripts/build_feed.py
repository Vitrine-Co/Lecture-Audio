#!/usr/bin/env python3
"""Construit episodes.json pour l'appli Écoute.

1. Retrouve le flux RSS de chaque podcast (API iTunes, par identifiant ou par recherche).
2. Garde les épisodes de 4 à 31 minutes, sans les bandes-annonces.
3. Range chaque épisode dans 1 ou 2 thèmes (mots-clés du titre et de la description).

Python 3 standard uniquement : rien à installer.
Pour ajouter un podcast : ajoute une ligne dans SOURCES (son identifiant Apple Podcasts
se trouve dans l'adresse podcasts.apple.com/.../idXXXXXXXX).
"""
import hashlib, html, json, re, sys, unicodedata, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "episodes.json"
MIN_S, MAX_S = 4 * 60, 31 * 60          # 31 min pour tolérer les arrondis ("30:40")
PER_SHOW = 150                          # épisodes récents examinés par podcast
UA = {"User-Agent": "Mozilla/5.0 (Ecoute podcast app; +https://github.com/Vitrine-Co/lecture-audio)"}

# cat = thème par défaut si aucun mot-clé ne tranche
SOURCES = [
    {"key": "cmv",     "id": 1228554342, "cat": "choix"},     # Change ma vie (Clotilde Dusoulier)
    {"key": "emo",     "term": "Émotions Louie Media", "match": "mettre des mots sur vos emotions", "cat": "emotions"},
    {"key": "emotrav", "id": 1502270391, "cat": "emotions"},  # Émotions (au travail)
    {"key": "midal",   "id": 1656668219, "cat": "estime"},    # Le podcast de Fabrice Midal
    {"key": "fabrice", "term": "J'ai demandé à Fabrice Midal", "match": "demande a fabrice", "cat": "choix"},
    {"key": "mediter", "id": 1593389915, "cat": "apaiser"},   # Méditer avec Fabrice Midal
    {"key": "powa",    "term": "Powa Podcast", "match": "powa", "cat": "estime"},
    {"key": "ankaoua", "term": "Ces questions que tout le monde se pose", "match": "ces questions que tout le monde", "cat": "choix"},
    {"key": "psyfous", "term": "La psy c'est pour les fous", "match": "pour les fous", "cat": "esprit"},
    {"key": "psynet",  "term": "Psychologie et Bien-être Psychologue.net", "match": "psychologue.net", "cat": "esprit"},
    {"key": "atelier", "term": "L'Atelier Psy", "match": "atelier psy", "cat": "esprit"},
]

THEMES = {
    "estime":    ["estime de soi", "confiance en soi", "confiance", "imposteur", "s'aimer", "amour de soi", "se comparer",
                  "comparaison", "perfectionnis", "complexe", "legitim", "s'affirmer", "affirmation", "oser", "timid",
                  "regard des autres", "jugement", "valeur", "bienveillance envers soi", "auto-critique", "autocritique"],
    "emotions":  ["emotion", "colere", "tristesse", "peur", "jalous", "honte", "culpabil", "joie", "hypersensib",
                  "pleurer", "frustration", "deception", "rancune", "envie", "sensibilite", "vulnerab"],
    "relations": ["couple", "amour", "rupture", "amitie", "amis", "famille", "parent", "mere", "pere", "relation",
                  "solitude", "seul", "conflit", "dire non", "limites", "toxique", "manipul", "narciss", "celibat",
                  "pardon", "communication", "attachement"],
    "choix":     ["choix", "choisir", "decision", "decider", "sens de", "donner du sens", "vocation", "reconversion",
                  "changer de vie", "carriere", "metier", "avenir", "objectif", "reve", "succes", "reussite", "argent",
                  "liberte", "risque", "courage", "regret", "echec", "ambition", "trouver sa voie", "sa place"],
    "stress":    ["stress", "anxi", "angoiss", "burn", "epuis", "fatigue", "sommeil", "rumin", "charge mentale",
                  "pression", "inquiet", "panique", "depress", "lacher prise", "lacher-prise", "deprime"],
    "habitudes": ["habitude", "motivation", "discipline", "procrastin", "productiv", "volonte", "routine",
                  "concentration", "energie", "passer a l'action", "agir", "resolution", "constance"],
    "esprit":    ["cerveau", "psychologie", "biais", "neuro", "inconscient", "croyance", "ego", "personnalite",
                  "comportement", "memoire", "pensee", "psychanal", "therapie", "psy "],
    "apaiser":   ["meditation", "mediter", "respiration", "respirer", "pleine conscience", "calme", "apais", "detente",
                  "gratitude", "moment present", "serenite", "paix interieure"],
}
SKIP = re.compile(r"bande[- ]annonce|trailer|teaser|\bannonce\b|^extrait|best of", re.I)
CUT = ["hébergé par", "heberge par", "suivez", "mon site", "newsletter", "publicité", "publicite", "instagram",
       "facebook", "abonnez-vous", "pour aller plus loin", "retrouvez", "💌", "🎥", "📱", "🤝", "📖", "🟣", "---"]
NS = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd", "content": "http://purl.org/rss/1.0/modules/content/"}


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("’", "'")


def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def itunes(src):
    if "id" in src:
        url = f"https://itunes.apple.com/lookup?id={src['id']}&country=FR&entity=podcast"
    else:
        q = urllib.parse.quote(src["term"])
        url = f"https://itunes.apple.com/search?term={q}&country=FR&media=podcast&entity=podcast&limit=15"
    res = json.loads(get(url)).get("results", [])
    for r in res:
        if not r.get("feedUrl"):
            continue
        if "id" in src or src["match"] in norm(r.get("collectionName", "") + " " + r.get("artistName", "")) \
                or src["match"] in norm(r.get("feedUrl", "")):
            return r
    return None


def duration(v):
    v = (v or "").strip()
    if not v:
        return 0
    try:
        if ":" in v:
            s = 0
            for p in v.split(":"):
                s = s * 60 + float(p)
            return int(s)
        return int(float(v))
    except ValueError:
        return 0


def clean(raw):
    t = re.sub(r"<(br|/p|/li|/div)[^>]*>", "\n", raw or "", flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    t = re.sub(r"https?://\S+", "", t)
    low, end = t.lower(), len(t)
    for m in CUT:
        i = low.find(m)
        if 60 < i < end:
            end = i
    t = re.sub(r"[ \t]+", " ", t[:end])
    t = re.sub(r"\s*\n\s*", "\n", t).strip()
    if len(t) > 420:
        t = t[:420].rsplit(" ", 1)[0] + "…"
    return t


def themes(title, desc, default):
    nt, nd = " " + norm(title) + " ", " " + norm(desc) + " "
    score = {}
    for th, kws in THEMES.items():
        s = sum(3 * nt.count(k) + nd.count(k) for k in kws)
        if s:
            score[th] = s
    best = sorted(score, key=lambda k: -score[k])
    if not best:
        return [default]
    out = best[:1]
    if len(best) > 1 and score[best[1]] >= max(2, score[best[0]] / 2):
        out.append(best[1])
    if default not in out and len(out) < 2 and score.get(default):
        out.append(default)
    return out


def parse(xml_bytes, src, show_art):
    root = ET.fromstring(xml_bytes)
    ch = root.find("channel")
    if ch is None:
        return [], ""
    title = (ch.findtext("title") or "").strip()
    eps = []
    for it in ch.findall("item")[:PER_SHOW]:
        t = (it.findtext("title") or "").strip()
        enc = it.find("enclosure")
        if not t or enc is None or not enc.get("url") or SKIP.search(t):
            continue
        if "video" in (enc.get("type") or ""):
            continue
        d = duration(it.findtext("itunes:duration", namespaces=NS))
        if not (MIN_S <= d <= MAX_S):
            continue
        raw = it.findtext("content:encoded", namespaces=NS) or it.findtext("description") \
            or it.findtext("itunes:summary", namespaces=NS) or ""
        desc = clean(raw)
        try:
            day = parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()
        except Exception:
            day = ""
        img = it.find("itunes:image", NS)
        img = img.get("href") if img is not None else ""
        guid = it.findtext("guid") or enc.get("url")
        ep = {"id": hashlib.sha1(guid.encode()).hexdigest()[:10], "t": t, "s": src["key"],
              "a": enc.get("url"), "d": d, "p": day, "x": desc, "c": themes(t, desc, src["cat"])}
        if img and img != show_art:
            ep["i"] = img
        eps.append(ep)
    return eps, title


def main():
    shows, eps = [], []
    for src in SOURCES:
        try:
            info = itunes(src)
            if not info:
                print(f"  ✗ {src['key']}: introuvable sur iTunes", file=sys.stderr)
                continue
            art = info.get("artworkUrl600") or info.get("artworkUrl100") or ""
            got, title = parse(get(info["feedUrl"], 60), src, art)
            shows.append({"k": src["key"], "n": info.get("collectionName") or title,
                          "by": info.get("artistName", ""), "img": art})
            eps += got
            print(f"  ✓ {src['key']}: {len(got)} épisodes ≤ 30 min ({info.get('collectionName')})")
        except Exception as e:  # un flux en panne ne doit pas bloquer les autres
            print(f"  ✗ {src['key']}: {e}", file=sys.stderr)
    seen, uniq = set(), []
    for e in sorted(eps, key=lambda e: e["p"], reverse=True):
        if e["id"] not in seen and e["a"] not in seen:
            seen.update((e["id"], e["a"]))
            uniq.append(e)
    if len(uniq) < 30:
        sys.exit(f"Seulement {len(uniq)} épisodes trouvés : episodes.json n'est pas modifié.")
    data = {"maj": datetime.now(timezone.utc).isoformat(timespec="minutes"), "shows": shows, "eps": uniq}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(uniq)} épisodes écrits dans {OUT.name}")


if __name__ == "__main__":
    main()
