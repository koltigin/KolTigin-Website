#!/usr/bin/env python3
"""Check generated public SEO outputs against the current source content."""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

from url_map import build_url_map

ROOT = Path(__file__).resolve().parents[1]
assert json.loads((ROOT / "content/url-map.json").read_text()) == build_url_map(ROOT), "URL map is stale"
ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
urls = [node.text for node in ET.parse(ROOT / "sitemap.xml").findall("s:url/s:loc", ns)]
assert len(urls) == len(set(urls))
for url in urls:
    p = ROOT / urlparse(url).path.lstrip("/") / "index.html"
    text = p.read_text()
    assert f'<link rel="canonical" href="{url}">' in text, f"canonical mismatch: {url}"
    assert not re.search(r'<meta name="robots"[^>]*noindex', text), url

for route, page, marker in [
    ("about", "about", "seo-static-content"),
    ("resume", "resume", "seo-static-content"),
    ("projects", "projects", '<div class="project-groups"><ul>'),
    ("writings", "blog", "writings-card"),
    ("guides", "guides", "guides-posts-list"),
    ("videos", "videos", "https://youtu.be/"),
    ("contact", "contact", None),
]:
    text = (ROOT / route / "index.html").read_text()
    assert re.search(rf'<article class="[^"]+ active" data-page="{page}">', text), route
    if marker:
        assert marker in text, route
workflow = (ROOT / ".github/workflows/generate-share.yml").read_text()
assert re.search(r'git add[^\n]*content/url-map\.json[^\n]*content/localized-dual-publish\.json', workflow)
print(f"SEO output checks passed: {len(urls)} canonicals, 7 direct section routes, URL map and workflow.")
