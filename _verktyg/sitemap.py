"""Skriver sitemap.xml utifrån sidorna som finns, med lastmod från git.

Kör:  python3 _verktyg/sitemap.py   (efter att du har ändrat eller lagt till en sida)

- Tar med varje .html-sida som har <link rel="canonical"> och inte är noindex.
- lastmod = senaste commit som rörde sidan (eller dess data, t.ex. dagbok/inlagg.js).
  Sidor med oincheckade ändringar får dagens datum.
- Ordning: startsidan, guidesidan, guiderna, sedan resten.
"""
import datetime, pathlib, re, subprocess

ROT = pathlib.Path(__file__).resolve().parent.parent
EXTRA = {"dagbok/index.html": ["dagbok/inlagg.js"], "index.html": ["dagbok/inlagg.js"]}
SIST = ("https://limna.se/dagbok/", "https://limna.se/app/", "https://limna.se/integritet.html")


def git(*a):
    return subprocess.run(["git", *a], cwd=ROT, capture_output=True, text=True).stdout.strip()


def datum(filer):
    if git("status", "--porcelain", "--", *filer):
        return datetime.date.today().isoformat()
    d = git("log", "-1", "--format=%cs", "--", *filer)
    return d or datetime.date.today().isoformat()


sidor = []
for f in sorted(ROT.glob("*.html")) + sorted(ROT.glob("*/index.html")):
    rel = f.relative_to(ROT).as_posix()
    if rel.startswith(("_", ".")):
        continue
    s = f.read_text()
    m = re.search(r'<link rel="canonical" href="([^"]+)"', s)
    if not m or re.search(r'<meta name="robots" content="[^"]*noindex', s):
        continue
    sidor.append((m.group(1), datum([rel] + EXTRA.get(rel, []))))


def ordning(x):
    u = x[0]
    if u == "https://limna.se/":
        return (0, "")
    if u == "https://limna.se/guider/":
        return (1, "")
    if u in SIST:
        return (3, SIST.index(u))
    return (2, u)


sidor.sort(key=ordning)
rader = "".join(f"  <url>\n    <loc>{u}</loc>\n    <lastmod>{d}</lastmod>\n  </url>\n" for u, d in sidor)
(ROT / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                 '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + rader + "</urlset>\n")
print(f"sitemap.xml: {len(sidor)} sidor")
