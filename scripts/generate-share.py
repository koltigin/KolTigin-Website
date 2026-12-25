#!/usr/bin/env python3
"""Generate crawler-readable Writing/Guide share pages, OG rasters, and sitemap.

Markdown remains the source of truth. Generated HTML/PNG/sitemap are derived.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    import cairosvg
except ImportError:  # Raster-only sites can still generate without the optional SVG renderer.
    cairosvg = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from public_url_policy import (  # noqa: E402
    DEFAULT_MODE,
    guide_alternates,
    is_localized_mode,
    normalize_mode,
    robots_for_destination,
    writing_alternates,
    x_default_url,
)
from url_map import UrlMapError, write_url_map  # noqa: E402
CANONICAL_ORIGIN = "https://koltigin.xyz"
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
RESERVED_GUIDE_DIRS = {"en", "tr", "index.json"}
RASTER_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
OG_SIZE = (1200, 630)
GOLD = (255, 216, 111, 255)
WHITE = (250, 250, 250, 255)
WHITE2 = (214, 214, 214, 255)
DIVIDER = (255, 216, 111, 220)
WRITING_OG_BACKGROUND = "assets/images/og/backgrounds/writing-og-background.png"
GUIDE_OG_BACKGROUND = "assets/images/og/backgrounds/guide-og-background.png"
OG_MARGIN_X = 72
OG_TITLE_MAX_RATIO = 0.74
OG_TITLE_TOP = 154
OG_CATEGORY_PT = 34
OG_TITLE_CATEGORY_GAP = 18
OG_AVATAR_SIZE = 114
OG_IDENTITY_BOTTOM = 48
OG_IDENTITY_GAP = 21
OG_DIVIDER_WIDTH = 3
OG_DIVIDER_HEIGHT_RATIO = 0.70
OG_BRAND_PT = 33
OG_BG_CENTERING = (0.5, 0.34)

WRITINGS_MARKER = "koltigin-share-writing"
GUIDES_MARKER = "koltigin-share-guide"
LOCALIZED_MANIFEST_REL = "content/localized-dual-publish.json"


class DualPublishError(RuntimeError):
    """Raised when dual-publish destinations collide or are ambiguous."""


class DestinationRegistry:
    """Claim generated public destinations; reject cross-item collisions."""

    def __init__(self) -> None:
        self._owners: dict[str, str] = {}

    @staticmethod
    def normalize(rel: str) -> str:
        path = str(rel or "").replace("\\", "/").strip("/")
        if path.endswith("/index.html"):
            path = path[: -len("/index.html")]
        elif path.endswith("index.html"):
            path = path[: -len("index.html")].rstrip("/")
        return path

    def claim(self, rel: str, owner: str) -> str:
        key = self.normalize(rel)
        if not key:
            raise DualPublishError(f"empty dual-publish destination for {owner}")
        previous = self._owners.get(key)
        if previous is not None and previous != owner:
            raise DualPublishError(
                f"output collision at '{key}': owned by {previous}, also claimed by {owner}"
            )
        self._owners[key] = owner
        return key

PUBLIC_SECTION_ROUTES = [
    {"id": "home", "path": "/", "dir": None},
    {"id": "about", "path": "/about/", "dir": "about"},
    {"id": "resume", "path": "/resume/", "dir": "resume"},
    {"id": "projects", "path": "/projects/", "dir": "projects"},
    {"id": "writings", "path": "/writings/", "dir": "writings"},
    {"id": "videos", "path": "/videos/", "dir": "videos"},
    {"id": "contact", "path": "/contact/", "dir": "contact"},
    {"id": "guides", "path": "/guides/", "dir": "guides"},
]


def parse_front_matter(text: str) -> tuple[dict, str]:
    raw = (text or "").replace("\r\n", "\n")
    if not raw.startswith("---"):
        return {}, raw
    close = raw.find("\n---", 3)
    if close == -1:
        return {}, raw
    meta: dict[str, str] = {}
    for line in raw[4:close].split("\n"):
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1].replace('\\"', '"')
        if key:
            meta[key] = value
    return meta, raw[close + 4 :].lstrip("\n")


def parse_string_array(value) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    raw = str(value or "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [str(item).strip() for item in parsed if str(item).strip()] if isinstance(parsed, list) else []


def load_json(path: Path, fallback):
    if not path.is_file():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return fallback


def origin(root: Path) -> str:
    site = load_json(root / "config" / "site.json", {})
    raw = str((site or {}).get("canonicalUrl") or CANONICAL_ORIGIN).strip()
    if not raw:
        raw = CANONICAL_ORIGIN
    return raw.rstrip("/")


def site_config(root: Path) -> dict:
    path = root / "config" / "site.json"
    if not path.is_file():
        raise RuntimeError(
            "config/site.json is missing. Set displayName and avatar there before generating share images."
        )
    data = load_json(path, None)
    if not isinstance(data, dict):
        raise RuntimeError("config/site.json is not valid JSON.")
    return data


def display_name(root: Path) -> str:
    name = str(site_config(root).get("displayName") or "").strip()
    if not name:
        raise RuntimeError(
            "config/site.json is missing a usable displayName. "
            "Set displayName to the author/site name shown on fallback covers. "
            "Do not leave it blank."
        )
    return name


def avatar_path(root: Path) -> Path:
    raw = str(site_config(root).get("avatar") or "").strip()
    if not raw:
        raise RuntimeError(
            "config/site.json is missing avatar. "
            "Set avatar to a local file such as ./assets/images/profile/your-photo.png"
        )
    if raw.startswith("http://") or raw.startswith("https://"):
        raise RuntimeError("config/site.json avatar must be a local file path, not a URL.")
    rel = raw[2:] if raw.startswith("./") else raw.lstrip("/")
    path = root / rel
    if not path.is_file():
        raise RuntimeError(
            f"Fallback avatar file not found: {rel} "
            "(from config/site.json avatar). Place a square PNG, JPEG, or WebP at that path."
        )
    if path.suffix.lower() not in RASTER_EXTS:
        raise RuntimeError(
            f"Fallback avatar must be PNG, JPEG, or WebP: {rel}"
        )
    return path


def writing_types(root: Path) -> list[dict]:
    pack = load_json(root / "config" / "writing-types.json", {"types": []})
    types = pack.get("types") if isinstance(pack, dict) else []
    return [item for item in types if isinstance(item, dict) and item.get("id")]


def type_by_id(root: Path, kind: str) -> dict:
    for item in writing_types(root):
        if item.get("id") == kind:
            return item
    return {"id": kind, "mode": "internal", "label": {"en": kind, "tr": kind}}


def is_external(root: Path, kind: str) -> bool:
    return str(type_by_id(root, kind).get("mode") or "") == "external"


def kind_label(root: Path, kind: str, lang: str) -> str:
    labels = type_by_id(root, kind).get("label") or {}
    if isinstance(labels, dict):
        return str(labels.get(lang) or labels.get("en") or kind)
    return str(labels or kind)


def writing_og_canonical(
    *,
    lang: str,
    kind: str,
    item_id: str,
    title: str = "",
    kicker: str = "",
    mode: str = "titled",
    cover_logos: list[str] | None = None,
) -> str:
    parts = [
            "og-v2",
            str(lang or ""),
            str(kind or ""),
            str(item_id or ""),
            str(title or ""),
            str(kicker or ""),
            str(mode or "titled"),
        ]
    if cover_logos:
        parts.append(json.dumps(cover_logos, ensure_ascii=False, separators=(",", ":")))
    return "\n".join(parts)


def writing_og_version(
    *,
    lang: str,
    kind: str,
    item_id: str,
    title: str = "",
    kicker: str = "",
    mode: str = "titled",
    cover_logos: list[str] | None = None,
) -> str:
    payload = writing_og_canonical(
        lang=lang,
        kind=kind,
        item_id=item_id,
        title=title,
        kicker=kicker,
        mode=mode,
        cover_logos=cover_logos,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def guide_og_version(*, lang: str, item_id: str, title: str, kicker: str, cover_logos: list[str] | None = None) -> str:
    payload = "\n".join([
        "guide-og-v3",
        str(lang or ""),
        str(item_id or ""),
        str(title or ""),
        str(kicker or ""),
        json.dumps(cover_logos or [], ensure_ascii=False, separators=(",", ":")),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def with_og_version(url: str, version: str) -> str:
    raw = str(url or "")
    token = str(version or "").strip()
    if not raw or not token:
        return raw
    stripped = re.sub(r"[?&]v=[^&#]*", "", raw).rstrip("?").replace("?&", "?")
    sep = "&" if "?" in stripped else "?"
    return f"{stripped}{sep}v={token}"


def locale_upper(text: str, lang: str) -> str:
    """Uppercase for OG kickers. Turkish i/ı mapping is locale-independent."""
    raw = str(text or "")
    if lang != "tr":
        return raw.upper()
    out: list[str] = []
    for ch in raw:
        if ch == "i":
            out.append("İ")
        elif ch == "ı":
            out.append("I")
        else:
            out.append(ch.upper())
    return "".join(out)


def turkish_upper(text: str) -> str:
    return locale_upper(text, "tr")


MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTHS_TR = (
    "Ocak",
    "Şubat",
    "Mart",
    "Nisan",
    "Mayıs",
    "Haziran",
    "Temmuz",
    "Ağustos",
    "Eylül",
    "Ekim",
    "Kasım",
    "Aralık",
)


def format_display_date(iso: str | None, lang: str) -> str:
    match = DATE_ISO.match(str(iso or "").strip())
    if not match:
        return ""
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return ""
    names = MONTHS_TR if lang == "tr" else MONTHS_EN
    return f"{day} {names[month - 1]} {year}"


def parse_inline_markdown(text: str) -> str:
    html_out = html.escape(text or "")
    html_out = re.sub(
        r"!\[([^\]]*)\]\(([^)]+)\)",
        lambda m: (
            f'<img src="{html.escape(m.group(2).strip())}" alt="{html.escape(m.group(1))}" loading="lazy">'
        ),
        html_out,
    )
    html_out = re.sub(r"`([^`]+)`", r"<code>\1</code>", html_out)
    html_out = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda m: (
            f'<a href="{html.escape(m.group(2).strip())}"'
            + (
                ' target="_blank" rel="noopener noreferrer"'
                if re.match(r"^https?://", m.group(2).strip(), flags=re.I)
                else ""
            )
            + f">{m.group(1)}</a>"
        ),
        html_out,
    )
    html_out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", html_out)
    html_out = re.sub(
        r"(^|[\s(])(https?://[^\s<]+)",
        lambda m: (
            f'{m.group(1)}<a href="{html.escape(m.group(2).rstrip(").,;"))}" target="_blank" rel="noopener noreferrer">'
            f"{html.escape(m.group(2).rstrip(').,;'))}</a>"
        ),
        html_out,
    )
    return html_out


def markdown_to_html(markdown: str, *, copy_label: str = "Copy") -> str:
    lines = str(markdown or "").replace("\r\n", "\n").split("\n")

    def table_cells(line: str) -> list[str]:
        line = re.sub(r"^\||(?<!\\)\|$", "", line.strip())
        return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line)]

    def table_start(index: int) -> bool:
        if index + 1 >= len(lines) or "|" not in lines[index]:
            return False
        columns = table_cells(lines[index + 1])
        return len(columns) == len(table_cells(lines[index])) and all(
            re.fullmatch(r":?-{3,}:?", column) for column in columns
        )
    out: list[str] = []
    i = 0
    copy = html.escape(copy_label)
    while i < len(lines):
        line = lines[i]
        if re.match(r"^```", line):
            lang = re.sub(r"^```", "", line).strip() or "text"
            code: list[str] = []
            i += 1
            while i < len(lines) and not re.match(r"^```", lines[i]):
                code.append(lines[i])
                i += 1
            i += 1
            out.append(
                '<div class="guide-code-wrap">'
                '<div class="guide-code-meta">'
                f"<span>{html.escape(lang)}</span>"
                f'<button type="button" class="guide-copy-btn" data-copy-code>{copy}</button>'
                "</div>"
                f"<pre><code>{html.escape(chr(10).join(code))}</code></pre>"
                "</div>"
            )
            continue
        heading = re.match(r"^(#{1,6}) ", line)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{parse_inline_markdown(line[level + 1 :])}</h{level}>")
            i += 1
            continue
        if re.match(r"^(-{3,}|_{3,})$", line.strip()):
            out.append("<hr>")
            i += 1
            continue
        if re.match(r"^>\s?", line):
            quote: list[str] = []
            while i < len(lines) and re.match(r"^>\s?", lines[i]):
                quote.append(re.sub(r"^>\s?", "", lines[i]))
                i += 1
            out.append(f"<blockquote><p>{parse_inline_markdown(' '.join(quote))}</p></blockquote>")
            continue
        if re.match(r"^[-*] ", line) or re.match(r"^\d+\. ", line):
            ordered = bool(re.match(r"^\d+\. ", line))
            items: list[str] = []
            while i < len(lines) and (
                re.match(r"^\d+\. ", lines[i]) if ordered else re.match(r"^[-*] ", lines[i])
            ):
                items.append(
                    "<li>"
                    + parse_inline_markdown(re.sub(r"^(?:[-*]|\d+\.)\s", "", lines[i]))
                    + "</li>"
                )
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue
        if not line.strip():
            i += 1
            continue
        para: list[str] = []
        if table_start(i):
            headers = table_cells(line)
            head = "".join(f'<th scope="col">{parse_inline_markdown(cell)}</th>' for cell in headers)
            rows = []
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = table_cells(lines[i])
                cells = (cells + [""] * len(headers))[:len(headers)]
                rows.append("<tr>" + "".join(f"<td>{parse_inline_markdown(cell)}</td>" for cell in cells) + "</tr>")
                i += 1
            out.append(
                f'<div class="guide-table-wrap"><table><thead><tr>{head}</tr></thead>'
                f"<tbody>{''.join(rows)}</tbody></table></div>"
            )
            continue
        while (
            i < len(lines)
            and lines[i].strip()
            and not table_start(i)
            and not re.match(r"^#{1,6} ", lines[i])
            and not re.match(r"^```", lines[i])
            and not re.match(r"^>\s?", lines[i])
            and not re.match(r"^[-*] ", lines[i])
            and not re.match(r"^\d+\. ", lines[i])
            and not re.match(r"^(-{3,}|_{3,})$", lines[i].strip())
        ):
            para.append(lines[i])
            i += 1
        out.append(f"<p>{parse_inline_markdown(' '.join(para))}</p>")
    return "\n".join(out)


def writing_share_bar(*, title: str, url: str, lang: str) -> str:
    page_url = str(url or "")
    headline = str(title or "")
    encoded_url = quote(page_url, safe="")
    encoded_title = quote(headline, safe="")
    compose = quote(f"{headline}\n{page_url}" if headline else page_url, safe="")
    share_label = "Paylaş" if lang == "tr" else "Share"
    return f"""
      <div class="share-actions" data-share-actions data-share-url="{html.escape(page_url, quote=True)}" data-share-title="{html.escape(headline, quote=True)}">
        <a class="share-action" data-share-network="x" href="https://x.com/intent/tweet?text={html.escape(encoded_title, quote=True)}&amp;url={html.escape(encoded_url, quote=True)}" target="_blank" rel="noopener noreferrer">X</a>
        <a class="share-action" data-share-network="linkedin" href="https://www.linkedin.com/sharing/share-offsite/?url={html.escape(encoded_url, quote=True)}" target="_blank" rel="noopener noreferrer">LinkedIn</a>
        <a class="share-action" data-share-network="farcaster" href="https://farcaster.xyz/~/compose?text={html.escape(compose, quote=True)}" target="_blank" rel="noopener noreferrer">Farcaster</a>
        <button type="button" class="share-action" data-share-native>{html.escape(share_label)}</button>
      </div>
    """


def writing_article_section(
    *,
    lang: str,
    title: str,
    body: str,
    category: str,
    date_iso: str | None,
    cover_src: str,
    canonical: str,
    brand: str,
) -> str:
    date_label = format_display_date(date_iso, lang)
    meta = " · ".join(part for part in (category, date_label) if part)
    back = "Yazılara dön" if lang == "tr" else "Back to writings"
    copy = "Kopyala" if lang == "tr" else "Copy"
    share = writing_share_bar(title=title, url=canonical, lang=lang)
    cover = ""
    if cover_src:
        cover = (
            f'<figure class="writings-detail-cover">'
            f'<img src="{html.escape(cover_src)}" alt="{html.escape(title)}" loading="lazy" decoding="async">'
            f"</figure>"
        )
    article = markdown_to_html(body, copy_label=copy)
    author = html.escape(brand)
    return f"""
      <section class="blog-post-detail" data-writing-article>
        <div class="writing-detail-toolbar">
          <a class="back-btn" href="/writings/">
            <ion-icon name="arrow-back-outline" aria-hidden="true"></ion-icon>
            <span>{html.escape(back)}</span>
          </a>
        </div>
        <header class="blog-post-header writing-intro-sticky">
          <div class="blog-post-meta">
            <p class="blog-category">{html.escape(meta)}</p>
          </div>
          <h1 class="h2 writings-detail-title">{html.escape(title)}</h1>
          <p class="blog-text">{html.escape(author)}</p>
          {share}
        </header>
        {cover}
        <div class="blog-post-content">
          {article}
        </div>
        {share}
      </section>
    """


def guide_article_html(*, lang: str, body: str) -> str:
    copy = "Kopyala" if lang == "tr" else "Copy"
    return markdown_to_html(body, copy_label=copy)


def project_names_by_guide(root: Path) -> dict[str, str]:
    projects = load_json(root / "projects" / "projects.json", {}) or {}
    names: dict[str, str] = {}
    if not isinstance(projects, dict):
        return names
    for rows in projects.values():
        if not isinstance(rows, list):
            continue
        for project in rows:
            if not isinstance(project, dict):
                continue
            name = str(project.get("name") or "").strip()
            links = project.get("links") if isinstance(project.get("links"), list) else []
            for link in links:
                guide_id = str((link or {}).get("guide") or "").strip() if isinstance(link, dict) else ""
                if guide_id and name:
                    names.setdefault(guide_id, name)
    return names


def static_guide_cards(root: Path, guides: list[dict], mode: str, *, lang: str = "en") -> str:
    base = origin(root)
    project_names = project_names_by_guide(root)
    guide_manifest = load_json(root / "content" / "guides" / "index.json", {}) or {}
    guide_order = guide_manifest.get("guides") if isinstance(guide_manifest, dict) else []
    order_by_id = {
        str(item_id): index
        for index, item_id in enumerate(guide_order if isinstance(guide_order, list) else [])
    }
    cards = []
    for fallback_index, item in enumerate(guides):
        data = (item.get("langs") or {}).get(lang)
        if not isinstance(data, dict):
            continue
        item_id = str(item.get("id") or "").strip()
        source_index = order_by_id.get(item_id, len(order_by_id) + fallback_index)
        alternates = guide_alternates(mode, base, item_id, item.get("langs") or {})
        href = alternates.get(lang)
        if not href:
            continue
        cover = str(data.get("cover") or "").strip()
        if cover:
            name = Path(cover.replace("\\", "/")).name
            cover_src = f"/assets/images/guides/{item_id}/{quote(name)}"
        else:
            version = guide_og_version(
                lang=lang,
                item_id=item_id,
                title=str(data.get("title") or item_id),
                kicker="Guide" if lang == "en" else "Rehber",
                cover_logos=data.get("coverLogos") or [],
            )
            cover_src = with_og_version(f"/assets/images/og/guides/{lang}/{item_id}.png", version)
        title = str(data.get("title") or item_id).strip()
        description = str(data.get("description") or "").strip()
        project = project_names.get(item_id, "")
        project_html = f'<p class="blog-category">{html.escape(project)}</p>' if project else ""
        excerpt_html = f'<p class="blog-text">{html.escape(description)}</p>' if description else ""
        cta = "Rehberi Aç" if lang == "tr" else "Read Guide"
        card = f"""
          <li class="blog-post-item">
            <a class="writings-card guides-card" href="{html.escape(href, quote=True)}" data-guide-open="{html.escape(item_id, quote=True)}" data-guide-lang="{lang.upper()}" data-guide-public-slug="{html.escape(str(data.get('slug') or ''), quote=True)}">
              <figure class="blog-banner-box writings-cover" data-cover-for="{html.escape(item_id, quote=True)}">
                <img src="{html.escape(cover_src, quote=True)}" alt="{html.escape(title, quote=True)}" loading="lazy" decoding="async">
              </figure>
              <div class="blog-content">
                <div class="blog-meta">{project_html}</div>
                <h3 class="h3 blog-item-title">{html.escape(title)}</h3>
                {excerpt_html}
                <span class="writings-card-cta">{html.escape(cta)}</span>
              </div>
            </a>
          </li>"""
        cards.append((str(data.get("date") or ""), source_index, item_id, card))
    cards.sort(key=lambda row: (row[0], -row[1], row[2]), reverse=True)
    return "\n".join(row[3] for row in cards)


def static_writing_cards(root: Path, writings: list[dict], mode: str, *, lang: str = "en") -> str:
    base = origin(root)
    cards = []
    for source_index, item in enumerate(writings):
        data = (item.get("langs") or {}).get(lang)
        if not isinstance(data, dict):
            continue
        kind = str(item.get("kind") or "").strip()
        item_id = str(item.get("id") or "").strip()
        href = writing_alternates(mode, base, kind, item_id, item.get("langs") or {}).get(lang)
        if not href:
            continue
        title = str(data.get("title") or item_id).strip()
        description = str(data.get("description") or "").strip()
        date_label = format_display_date(data.get("date"), lang)
        category = kind_label(root, kind, lang)
        meta = " · ".join(part for part in (category, date_label) if part)
        cover = str(data.get("cover") or "").strip()
        cover_src = (
            "/assets/images/blog/" + quote(Path(cover.replace("\\", "/")).name)
            if cover
            else f"/assets/images/og/writings/{lang}/{kind}/{item_id}.png"
        )
        cta = "Yazıyı Oku →" if lang == "tr" else "Read →"
        card = f"""
          <li class="blog-post-item">
            <a class="writings-card" href="{html.escape(href, quote=True)}">
              <figure class="blog-banner-box writings-cover" data-cover-for="{html.escape(f'{kind}/{item_id}', quote=True)}">
                <img src="{html.escape(cover_src, quote=True)}" alt="{html.escape(title, quote=True)}" loading="lazy" decoding="async">
              </figure>
              <div class="blog-content">
                <div class="blog-meta"><p class="blog-category">{html.escape(meta)}</p></div>
                <h3 class="h3 blog-item-title">{html.escape(title)}</h3>
                <p class="blog-text">{html.escape(description)}</p>
                <span class="writings-card-cta">{html.escape(cta)}</span>
              </div>
            </a>
          </li>"""
        cards.append((str(data.get("date") or ""), source_index, f"{kind}/{item_id}", card))
    manifest = load_json(root / "content" / "index.json", {}) or {}
    next_index = len(cards)
    for kind_meta in writing_types(root):
        kind = str(kind_meta.get("id") or "").strip()
        if not kind or not is_external(root, kind):
            continue
        entry = manifest.get(kind) if isinstance(manifest, dict) else None
        files = entry.get(lang, []) if isinstance(entry, dict) else entry if isinstance(entry, list) else []
        for filename in files:
            path = root / "content" / kind / lang / str(filename)
            if not path.is_file():
                continue
            meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
            href = str(meta.get("externalUrl") or "").strip()
            if not re.match(r"^https?://", href, flags=re.IGNORECASE):
                continue
            item_id = path.stem
            title = str(meta.get("title") or item_id).strip()
            description = str(meta.get("summary") or meta.get("excerpt") or excerpt(body)).strip()
            date = published_date(meta.get("date"))
            date_label = format_display_date(date, lang)
            category = "X Thread" if str(meta.get("thread") or "").lower() == "true" else kind_label(root, kind, lang)
            meta_label = " · ".join(part for part in (category, date_label) if part)
            cover = str(meta.get("cover") or meta.get("image") or "").strip()
            cover_html = ""
            if cover:
                cover_src = "/assets/images/blog/" + quote(Path(cover.replace("\\", "/")).name)
                cover_html = f"""<figure class="blog-banner-box writings-cover" data-cover-for="{html.escape(f'{kind}/{item_id}', quote=True)}">
                <img src="{html.escape(cover_src, quote=True)}" alt="{html.escape(title, quote=True)}" loading="lazy" decoding="async">
              </figure>"""
            cta_config = kind_meta.get("cta") if isinstance(kind_meta.get("cta"), dict) else {}
            cta = str(cta_config.get(lang) or cta_config.get("en") or "View on X →")
            card = f"""
          <li class="blog-post-item">
            <a class="writings-card" href="{html.escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">
              {cover_html}
              <div class="blog-content">
                <div class="blog-meta"><p class="blog-category">{html.escape(meta_label)}</p></div>
                <h3 class="h3 blog-item-title">{html.escape(title)}</h3>
                <p class="blog-text">{html.escape(description)}</p>
                <span class="writings-card-cta">{html.escape(cta)}</span>
              </div>
            </a>
          </li>"""
            cards.append((str(date or ""), next_index, f"{kind}/{item_id}", card))
            next_index += 1
    cards.sort(key=lambda row: (row[0], -row[1], row[2]), reverse=True)
    return "\n".join(row[3] for row in cards)


def activate_section_html(source: str, route_id: str) -> str:
    targets = {
        "about": ("about", "about"),
        "resume": ("resume", "resume"),
        "projects": ("projects-page", "projects"),
        "writings": ("blog", "blog"),
        "videos": ("videos", "videos"),
        "contact": ("contact", "contact"),
        "guides": ("guides-page", "guides"),
    }
    article_class, nav_page = targets.get(route_id, ("about", "about"))
    html_out = re.sub(r'(<article class="[^"]+) active(" data-page=)', r"\1\2", source, count=1)
    html_out = html_out.replace(
        f'<article class="{article_class}" data-page=',
        f'<article class="{article_class} active" data-page=',
        1,
    )
    html_out = re.sub(
        r' class="navbar-link active"( data-nav-link data-nav-page="[^"]+") aria-current="page"',
        r' class="navbar-link"\1',
        html_out,
        count=1,
    )
    html_out = html_out.replace(
        f'class="navbar-link" data-nav-link data-nav-page="{nav_page}"',
        f'class="navbar-link active" data-nav-link data-nav-page="{nav_page}" aria-current="page"',
        1,
    )
    return html_out


def excerpt(body: str, limit: int = 160) -> str:
    chunks: list[str] = []
    for line in (body or "").split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("```"):
            if chunks:
                break
            continue
        stripped = re.sub(r"[*_`>#]+", "", stripped)
        stripped = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", stripped)
        chunks.append(stripped)
        text = " ".join(chunks)
        if len(text) >= limit:
            return text[: limit - 1].rstrip() + "…"
    return " ".join(chunks)[:limit].strip()


def first_heading(markdown: str) -> str:
    _meta, body = parse_front_matter(markdown)
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def first_paragraph(markdown: str) -> str:
    _meta, body = parse_front_matter(markdown)
    return excerpt(body)


def has_cover(value: str) -> bool:
    raw = str(value or "").strip().lower()
    return bool(raw) and raw not in {"null", "none", "false"}


def resolve_cover(root: Path, cover: str, *, guide_id: str = "") -> Path | None:
    value = str(cover or "").strip()
    if not has_cover(value):
        return None
    if value.startswith("http://") or value.startswith("https://"):
        return None
    rel = value.replace("./", "").lstrip("/")
    candidates = []
    if guide_id:
        candidates.append(root / "assets/images/guides" / guide_id / Path(rel).name)
        candidates.append(root / rel)
    candidates.extend(
        [
            root / "assets/images/blog" / Path(rel).name,
            root / rel,
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def load_font(root: Path, weight: str, size: int) -> ImageFont.FreeTypeFont:
    name = "Poppins-SemiBold.ttf" if weight == "semibold" else "Poppins-Regular.ttf"
    path = root / "assets/fonts" / name
    if not path.is_file():
        raise RuntimeError("Poppins fonts are missing under assets/fonts/")
    return ImageFont.truetype(str(path), max(8, int(round(size))))


def wrap_lines(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int, max_lines: int) -> list[str]:
    words = str(text or "").split()
    if not words:
        return [""]

    def split_token(token: str) -> list[str]:
        if draw.textlength(token, font=font) <= max_width:
            return [token]
        parts: list[str] = []
        buf = ""
        for ch in token:
            trial = buf + ch
            if buf and draw.textlength(trial, font=font) > max_width:
                parts.append(buf)
                buf = ch
            else:
                buf = trial
        if buf:
            parts.append(buf)
        return parts or [token]

    tokens: list[str] = []
    for word in words:
        tokens.extend(split_token(word))
    lines: list[str] = []
    current = ""
    for word in tokens:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = word
        if len(lines) == max_lines - 1:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines:
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > max_width:
            lines[-1] = lines[-1][:-1]
        if not lines[-1].endswith("…"):
            lines[-1] = (lines[-1].rstrip() + "…") if lines[-1] else "…"
    return lines[:max_lines]


def _scale_pt(x: float, y: float, size: float, left: float, top: float) -> tuple[int, int]:
    s = size / 512.0
    return int(round(left + x * s)), int(round(top + y * s))


def _stroke_poly(draw: ImageDraw.ImageDraw, points: list[tuple[int, int]], color, width: int) -> None:
    if len(points) < 2:
        return
    draw.line(points, fill=color, width=width, joint="curve")
    rad = max(1, width // 2)
    for x, y in points:
        draw.ellipse((x - rad, y - rad, x + rad, y + rad), fill=color)


def paste_ionicon(img: Image.Image, kind: str, cx: int, top: int, size: int) -> None:
    """Rasterize the same Ionicon 5 outline paths vendored in assets/icons/."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    left = cx - size / 2
    width = max(2, int(round(32 / 512 * size)))
    color = (*GOLD[:3], 255)
    # assets/icons/code-slash-outline.svg  (notes + guides)
    # M160 368L32 256l128-112 M352 368l128-112-128-112 M304 96l-96 320
    if kind in {"notes", "guide"}:
        paths = [
            [(160, 368), (32, 256), (160, 144)],
            [(352, 368), (480, 256), (352, 144)],
            [(304, 96), (208, 416)],
        ]
    else:
        # assets/icons/document-text-outline.svg — outline + two text strokes
        paths = [
            [(144, 48), (242, 48), (400, 206), (400, 416), (144, 416), (112, 96), (144, 48)],
            [(256, 56), (256, 176), (376, 176)],
            [(176, 288), (336, 288)],
            [(176, 368), (336, 368)],
        ]
    for path in paths:
        _stroke_poly(draw, [_scale_pt(x, y, size, left, top) for x, y in path], color, width)
    img.paste(Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB"))


def circular_avatar(path: Path, size: int) -> Image.Image:
    src = Image.open(path).convert("RGBA")
    fitted = ImageOps.fit(src, (size, size), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(fitted, (0, 0), mask)
    ring = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((1, 1, size - 2, size - 2), outline=(255, 216, 111, 115), width=max(1, round(size / 42)))
    out.alpha_composite(ring)
    return out


def paint_card_background(img: Image.Image) -> None:
    pixels = img.load()
    width, height = img.size
    start = (42, 38, 24)
    end = (18, 18, 18)
    denom = max(width + height - 2, 1)
    for y in range(height):
        for x in range(width):
            t = (x + y) / denom
            pixels[x, y] = (
                int(start[0] + (end[0] - start[0]) * t),
                int(start[1] + (end[1] - start[1]) * t),
                int(start[2] + (end[2] - start[2]) * t),
            )


def og_background_rel(kind: str) -> str:
    if str(kind or "") == "guide":
        return GUIDE_OG_BACKGROUND
    return WRITING_OG_BACKGROUND


def load_og_background(root: Path, kind: str) -> Image.Image:
    rel = og_background_rel(kind)
    path = root / rel
    if not path.is_file():
        raise RuntimeError(
            f"OG master background not found: {rel}. "
            "Place the Writing/Guide master PNG under assets/images/og/backgrounds/."
        )
    try:
        source = Image.open(path)
        source.load()
    except OSError as exc:
        raise RuntimeError(f"OG master background could not be read: {rel}") from exc
    return ImageOps.fit(source.convert("RGB"), OG_SIZE, method=Image.Resampling.LANCZOS, centering=OG_BG_CENTERING)


def title_max_width(og_w: int) -> int:
    ratio_w = int(round(OG_TITLE_MAX_RATIO * og_w))
    margin_w = og_w - 2 * OG_MARGIN_X
    return max(320, min(ratio_w, margin_w))


def fit_og_title(
    draw: ImageDraw.ImageDraw, root: Path, title: str, max_width: int
) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    max_lines = 3
    max_block = 188
    for size in range(44, 27, -2):
        font = load_font(root, "semibold", size)
        lead = int(round(size * 1.22))
        lines = wrap_lines(draw, title, font, max_width, max_lines)
        if lead * len(lines) > max_block:
            continue
        if all(draw.textlength(line, font=font) <= max_width for line in lines):
            return font, lines, lead
    font = load_font(root, "semibold", 28)
    lead = int(round(28 * 1.22))
    return font, wrap_lines(draw, title, font, max_width, max_lines), lead


def draw_text_with_shadow(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.ImageFont,
    fill,
    anchor: str,
) -> None:
    x, y = xy
    shadow = (18, 16, 14)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1)):
        draw.text((x + dx, y + dy), text, font=font, fill=shadow, anchor=anchor)
    draw.text(xy, text, font=font, fill=fill, anchor=anchor)


def identity_row_geometry(draw: ImageDraw.ImageDraw, root: Path, og_w: int, og_h: int) -> dict:
    brand = display_name(root)
    brand_font = load_font(root, "regular", OG_BRAND_PT)
    brand_w = int(draw.textlength(brand, font=brand_font))
    identity_y = og_h - OG_IDENTITY_BOTTOM - OG_AVATAR_SIZE
    divider_h = int(round(OG_AVATAR_SIZE * OG_DIVIDER_HEIGHT_RATIO))
    row_w = OG_AVATAR_SIZE + OG_IDENTITY_GAP + OG_DIVIDER_WIDTH + OG_IDENTITY_GAP + brand_w
    row_x = (og_w - row_w) // 2
    x_avatar = row_x
    div_x = x_avatar + OG_AVATAR_SIZE + OG_IDENTITY_GAP
    div_y0 = identity_y + (OG_AVATAR_SIZE - divider_h) // 2
    div_y1 = div_y0 + divider_h
    brand_x = div_x + OG_DIVIDER_WIDTH + OG_IDENTITY_GAP
    brand_y = identity_y + OG_AVATAR_SIZE // 2
    return {
        "title_top": OG_TITLE_TOP,
        "category_pt": OG_CATEGORY_PT,
        "avatar_size": OG_AVATAR_SIZE,
        "avatar_xy": (x_avatar, identity_y),
        "divider": (div_x, div_y0, div_x, div_y1),
        "brand_xy": (brand_x, brand_y),
        "brand": brand,
        "brand_pt": OG_BRAND_PT,
        "divider_width": OG_DIVIDER_WIDTH,
        "row_width": row_w,
        "brand_font": brand_font,
    }


def save_png_if_changed(img: Image.Image, dest: Path) -> None:
    """Write PNG only when encoded bytes differ (keeps regenerate deterministic)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    payload = buf.getvalue()
    if dest.is_file() and dest.read_bytes() == payload:
        return
    dest.write_bytes(payload)


def resolve_cover_logo(root: Path, raw_path: str) -> Path | None:
    raw = str(raw_path or "").strip().split("?", 1)[0]
    if not raw or re.match(r"^[a-z]+://", raw, re.I):
        return None
    rel = raw.lstrip("./")
    if not rel.startswith("assets/images/") or ".." in Path(rel).parts:
        return None
    path = (root / rel).resolve()
    images_root = (root / "assets" / "images").resolve()
    if images_root not in path.parents or not path.is_file():
        return None
    return path


def load_cover_logo(path: Path, max_width: int, max_height: int) -> Image.Image | None:
    try:
        if path.suffix.lower() == ".svg":
            if cairosvg is None:
                raise RuntimeError("CairoSVG is required to render SVG cover logos")
            payload = cairosvg.svg2png(url=str(path), output_width=max_width * 2)
            image = Image.open(io.BytesIO(payload)).convert("RGBA")
        else:
            image = Image.open(path).convert("RGBA")
        alpha_box = image.getchannel("A").getbbox()
        if alpha_box:
            image = image.crop(alpha_box)
        if image.width < 1 or image.height < 1:
            return None
        scale = min(max_width / image.width, max_height / image.height)
        target = (
            max(1, int(round(image.width * scale))),
            max(1, int(round(image.height * scale))),
        )
        image = image.resize(target, Image.Resampling.LANCZOS)
        return image
    except (OSError, ValueError):
        return None


def draw_cover_logos(img: Image.Image, root: Path, paths: list[str]) -> bool:
    resolved = [path for raw in paths if (path := resolve_cover_logo(root, raw))]
    if not resolved:
        return False
    width = img.width - 2 * OG_MARGIN_X
    band_height = 112
    count = len(resolved)
    gap = max(1, min(14, int(40 / count ** 0.5)))
    cell_width = max(1, min(260, (width - gap * (count - 1)) // count))
    logo_height = min(112, band_height)
    row_width = count * cell_width + max(0, count - 1) * gap
    x = (img.width - row_width) // 2
    y = 75 + (band_height - logo_height) // 2
    pasted = False
    for path in resolved:
        logo = load_cover_logo(path, cell_width, logo_height)
        if logo:
            lx = x + (cell_width - logo.width) // 2
            ly = y + (logo_height - logo.height) // 2
            img.paste(logo, (lx, ly), logo)
            pasted = True
        x += cell_width + gap
    return pasted


def render_fallback_png(root: Path, dest: Path, *, title: str, kicker: str, kind: str, lang: str = "en", cover_logos: list[str] | None = None) -> None:
    og_w, og_h = OG_SIZE
    img = load_og_background(root, kind)
    has_cover_logos = draw_cover_logos(img, root, cover_logos or [])
    draw = ImageDraw.Draw(img)
    max_text = title_max_width(og_w)
    title_font, lines, title_lead = fit_og_title(draw, root, title, max_text)
    kicker_font = load_font(root, "regular", OG_CATEGORY_PT)
    spec = identity_row_geometry(draw, root, og_w, og_h)
    cx = og_w // 2
    kicker_h = int(round(OG_CATEGORY_PT * 1.2))
    logo_title_shift = {1: 110, 2: 90, 3: 60}.get(len(lines), 60) if has_cover_logos else 0
    title_top = OG_TITLE_TOP + logo_title_shift
    category = locale_upper(str(kicker or "").strip(), lang)

    y = title_top
    for line in lines:
        draw_text_with_shadow(
            draw,
            (cx, int(round(y + title_lead / 2))),
            line,
            title_font,
            WHITE,
            "mm",
        )
        y += title_lead
    if category:
        y += OG_TITLE_CATEGORY_GAP
        draw_text_with_shadow(
            draw,
            (cx, int(round(y + kicker_h / 2))),
            category,
            kicker_font,
            GOLD[:3],
            "mm",
        )

    avatar = circular_avatar(avatar_path(root), spec["avatar_size"])
    x_avatar, ay = spec["avatar_xy"]
    img.paste(avatar, (x_avatar, ay), avatar)
    x0, y0, x1, y1 = spec["divider"]
    if y1 > y0:
        draw.line((x0, y0, x1, y1), fill=GOLD[:3], width=spec["divider_width"])
    draw_text_with_shadow(
        draw,
        spec["brand_xy"],
        spec["brand"],
        spec["brand_font"],
        WHITE,
        "lm",
    )
    save_png_if_changed(img, dest)


def render_cover_png(src: Path, dest: Path) -> bool:
    suffix = src.suffix.lower()
    if suffix not in RASTER_EXTS:
        return False
    try:
        image = Image.open(src)
        image.load()
    except OSError:
        return False
    fitted = ImageOps.fit(image.convert("RGB"), OG_SIZE, method=Image.Resampling.LANCZOS)
    save_png_if_changed(fitted, dest)
    return True


def png_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return image.size


def writing_share_path(lang: str, kind: str, item_id: str) -> str:
    return f"writings/{lang}/{kind}/{item_id}/index.html"


def writing_og_path(lang: str, kind: str, item_id: str) -> str:
    return f"assets/images/og/writings/{lang}/{kind}/{item_id}.png"


def guide_share_path(lang: str, item_id: str) -> str:
    code = "TR" if lang == "tr" else "EN"
    return f"guides/{item_id}/{code}/index.html"


def guide_public_url(base: str, item_id: str, lang: str) -> str:
    code = "TR" if lang == "tr" else "EN"
    return abs_url(base, f"guides/{item_id}/{code}/")


def guide_og_path(lang: str, item_id: str) -> str:
    return f"assets/images/og/guides/{lang}/{item_id}.png"


def abs_url(base: str, rel: str) -> str:
    return f"{base}/{rel.lstrip('/')}"


DATE_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
DATE_EU = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


def published_date(value: object) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    match = DATE_ISO.match(raw)
    if match:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
        return None
    match = DATE_EU.match(raw)
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return None


def json_ld_payload(
    *,
    schema_type: str,
    headline: str,
    description: str,
    author: str,
    image: str,
    url: str,
    in_language: str,
    date_published: str | None = None,
    date_modified: str | None = None,
) -> dict:
    data = {
        "@context": "https://schema.org",
        "@type": schema_type,
        "headline": headline,
        "description": description,
        "author": {"@type": "Person", "name": author},
        "image": image,
        "url": url,
        "mainEntityOfPage": url,
        "inLanguage": in_language,
    }
    if date_published:
        data["datePublished"] = date_published
    if date_modified:
        data["dateModified"] = date_modified
    return data


def json_ld_script(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'  <script type="application/ld+json">{payload}</script>'


def writing_head_extras(
    *,
    lang: str,
    marker: str,
    alternates: dict[str, str],
    json_ld: dict,
    robots: str | None = None,
) -> str:
    extras = [f'  <meta name="{html.escape(marker)}" content="1">']
    if robots:
        extras.append(f'  <meta name="robots" content="{html.escape(robots)}">')
    for code, url in alternates.items():
        extras.append(
            f'  <link rel="alternate" hreflang="{html.escape(code)}" href="{html.escape(url)}">'
        )
    x_default = x_default_url(alternates)
    if x_default:
        extras.append(
            f'  <link rel="alternate" hreflang="x-default" href="{html.escape(x_default)}">'
        )
    extras.append('  <meta property="og:image:width" content="1200">')
    extras.append('  <meta property="og:image:height" content="630">')
    extras.append(json_ld_script(json_ld))
    extras.append(
        f'  <script>try{{localStorage.setItem("siteLang","{html.escape(lang)}");}}catch(e){{}}</script>'
    )
    return "\n".join(extras)


def strip_robots_meta(source: str) -> str:
    return re.sub(
        r"\n?\s*<meta\s+name=[\"']robots[\"']\s+content=[\"'][^\"']*[\"']\s*/?>",
        "",
        source,
        flags=re.IGNORECASE,
    )


def inject_content_identity_attrs(
    source: str,
    *,
    content_id: str,
    content_kind: str = "",
    en_slug: str = "",
    tr_slug: str = "",
) -> str:
    """Attach stable identity metadata for future cutover. Does not change SEO URLs."""
    attrs = [f'data-content-id="{html.escape(content_id, quote=True)}"']
    if content_kind:
        attrs.append(f'data-content-kind="{html.escape(content_kind, quote=True)}"')
    if en_slug:
        attrs.append(f'data-en-slug="{html.escape(en_slug, quote=True)}"')
    if tr_slug:
        attrs.append(f'data-tr-slug="{html.escape(tr_slug, quote=True)}"')
    attr_text = " " + " ".join(attrs)

    def replacer(match: re.Match[str]) -> str:
        tag = match.group(0)
        cleaned = re.sub(
            r'\sdata-(?:content-id|content-kind|en-slug|tr-slug)="[^"]*"',
            "",
            tag,
            flags=re.IGNORECASE,
        )
        if cleaned.endswith(">"):
            return cleaned[:-1] + attr_text + ">"
        return cleaned + attr_text

    updated, count = re.subn(r"<html\b[^>]*>", replacer, source, count=1, flags=re.IGNORECASE)
    return updated if count else source


def writing_detail_html(
    source: str,
    *,
    lang: str,
    title: str,
    description: str,
    canonical: str,
    image: str,
    article_html: str,
    alternates: dict[str, str],
    json_ld: dict,
    content_id: str = "",
    content_kind: str = "",
    en_slug: str = "",
    tr_slug: str = "",
    robots: str | None = None,
) -> str:
    if '<meta name="description"' in source and 'rel="canonical"' in source:
        html_out = patch_section_head(
            strip_homepage_jsonld(source),
            title=title,
            description=description,
            canonical=canonical,
            image=image,
        )
        html_out = strip_robots_meta(html_out)
        if content_id:
            html_out = inject_content_identity_attrs(
                html_out,
                content_id=content_id,
                content_kind=content_kind,
                en_slug=en_slug,
                tr_slug=tr_slug,
            )
        html_out = re.sub(
            r'(<html[^>]*\blang=")[^"]*(")',
            rf"\1{html.escape(lang)}\2",
            html_out,
            count=1,
            flags=re.IGNORECASE,
        )
        html_out = re.sub(
            r'(<meta property="og:type" content=")[^"]*(")',
            r"\1article\2",
            html_out,
            count=1,
            flags=re.IGNORECASE,
        )
        html_out = re.sub(
            r'(<meta property="og:locale" content=")[^"]*(")',
            rf'\1{"tr_TR" if lang == "tr" else "en_US"}\2',
            html_out,
            count=1,
            flags=re.IGNORECASE,
        )
        extras = writing_head_extras(
            lang=lang,
            marker=WRITINGS_MARKER,
            alternates=alternates,
            json_ld=json_ld,
            robots=robots,
        )
        html_out = html_out.replace("</head>", extras + "\n</head>", 1)
        html_out = html_out.replace('class="about active"', 'class="about"', 1)
        html_out = html_out.replace('class="blog"', 'class="blog active"', 1)
        html_out = html_out.replace(
            'navbar-link active" data-nav-link data-nav-page="about" aria-current="page"',
            'navbar-link" data-nav-link data-nav-page="about"',
            1,
        )
        html_out = html_out.replace(
            'navbar-link" data-nav-link data-nav-page="blog">',
            'navbar-link active" data-nav-link data-nav-page="blog" aria-current="page">',
            1,
        )
        html_out = re.sub(
            r'(<nav class="writings-filter"[^>]*)>',
            r"\1 hidden>",
            html_out,
            count=1,
        )
        if "data-writings-view" in html_out:
            html_out = re.sub(
                r"<div data-writings-view>[\s\S]*?</div>",
                lambda _match: f'<div data-writings-view>\n{article_html}\n        </div>',
                html_out,
                count=1,
            )
        else:
            html_out = html_out.replace(
                "</body>",
                f"<main>{article_html}</main>\n</body>",
                1,
            )
        return html_out

    hreflang = []
    for code, url in alternates.items():
        hreflang.append(
            f'  <link rel="alternate" hreflang="{html.escape(code)}" href="{html.escape(url)}">'
        )
    if "en" in alternates:
        hreflang.append(
            f'  <link rel="alternate" hreflang="x-default" href="{html.escape(alternates["en"])}">'
        )
    robots_line = (
        f'  <meta name="robots" content="{html.escape(robots)}">\n' if robots else ""
    )
    identity_bits = []
    if content_id:
        identity_bits.append(f'data-content-id="{html.escape(content_id, quote=True)}"')
        if content_kind:
            identity_bits.append(f'data-content-kind="{html.escape(content_kind, quote=True)}"')
        if en_slug:
            identity_bits.append(f'data-en-slug="{html.escape(en_slug, quote=True)}"')
        if tr_slug:
            identity_bits.append(f'data-tr-slug="{html.escape(tr_slug, quote=True)}"')
    identity = (" " + " ".join(identity_bits)) if identity_bits else ""
    return f"""<!DOCTYPE html>
<html lang="{html.escape(lang)}"{identity}>
<head>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-CD89YCN426"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());

  gtag('config', 'G-CD89YCN426');
</script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="{html.escape(WRITINGS_MARKER)}" content="1">
{robots_line}  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}">
  <link rel="canonical" href="{html.escape(canonical)}">
{chr(10).join(hreflang)}
  <meta property="og:type" content="article">
  <meta property="og:title" content="{html.escape(title)}">
  <meta property="og:description" content="{html.escape(description)}">
  <meta property="og:url" content="{html.escape(canonical)}">
  <meta property="og:image" content="{html.escape(image)}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:locale" content="{'tr_TR' if lang == 'tr' else 'en_US'}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(title)}">
  <meta name="twitter:description" content="{html.escape(description)}">
  <meta name="twitter:image" content="{html.escape(image)}">
{json_ld_script(json_ld)}
  <link rel="stylesheet" href="/assets/css/style.css">
  <script>try{{localStorage.setItem("siteLang","{html.escape(lang)}");}}catch(e){{}}</script>
</head>
<body>
<main>
{article_html}
</main>
<script src="/assets/js/share-actions.js"></script>
</body>
</html>
"""


def discover_writings(root: Path) -> list[dict]:
    items: dict[tuple[str, str], dict] = {}
    for kind_meta in writing_types(root):
        kind = str(kind_meta.get("id") or "")
        if not kind or is_external(root, kind):
            continue
        for lang in ("en", "tr"):
            folder = root / "content" / kind / lang
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.md")):
                item_id = path.stem
                if not ID_RE.match(item_id):
                    continue
                meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
                key = (kind, item_id)
                rec = items.setdefault(
                    key,
                    {"kind": kind, "id": item_id, "langs": {}},
                )
                rec["langs"][lang] = {
                    "title": str(meta.get("title") or item_id).strip(),
                    "description": str(meta.get("summary") or meta.get("excerpt") or excerpt(body)).strip(),
                    "cover": str(meta.get("cover") or meta.get("image") or "").strip(),
                    "coverLogos": parse_string_array(meta.get("coverLogos")),
                    "date": published_date(meta.get("date")),
                    "updated": published_date(meta.get("updated") or meta.get("modified")),
                    "slug": str(meta.get("slug") or "").strip(),
                    "body": body,
                }
    return [items[key] for key in sorted(items)]


def discover_guides(root: Path) -> list[dict]:
    guides_root = root / "content" / "guides"
    items = []
    if not guides_root.is_dir():
        return items
    for folder in sorted(guides_root.iterdir()):
        if not folder.is_dir() or folder.name in RESERVED_GUIDE_DIRS or not ID_RE.match(folder.name):
            continue
        rec = {"id": folder.name, "langs": {}}
        for lang, filename in (("en", "EN.md"), ("tr", "TR.md")):
            path = folder / filename
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            meta, body = parse_front_matter(text)
            title = first_heading(text) or folder.name
            if not title.strip() or title.strip() == "#":
                continue
            rec["langs"][lang] = {
                "title": title,
                "description": first_paragraph(text),
                "cover": str(meta.get("cover") or meta.get("image") or "").strip(),
                "coverLogos": parse_string_array(meta.get("coverLogos")),
                "date": published_date(meta.get("date")),
                "updated": published_date(meta.get("updated") or meta.get("modified")),
                "slug": str(meta.get("slug") or "").strip(),
                "body": body,
            }
        if rec["langs"]:
            items.append(rec)
    return items


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def prune_generated(root: Path, keep: set[Path], bases: list[Path]) -> list[str]:
    removed = []
    for base in bases:
        if not base.exists():
            continue
        if base.is_file():
            if base.resolve() not in keep:
                base.unlink()
                removed.append(str(base.relative_to(root)))
            continue
        for path in sorted(base.rglob("*"), reverse=True):
            resolved = path.resolve()
            if "backgrounds" in path.parts and path.parent.name == "backgrounds":
                continue
            if path.is_file() and resolved not in keep:
                if path.name == "index.html" or path.suffix.lower() in {".png", ".md"} or path.name == "index.json":
                    path.unlink()
                    removed.append(str(path.relative_to(root)))
            elif path.is_dir():
                try:
                    next(path.iterdir())
                except StopIteration:
                    path.rmdir()
    return removed


SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def sitemap_lastmod(value: object) -> str | None:
    return published_date(value)


def sitemap_xml(_base: str, urls: list[dict]) -> str:
    """Google-compatible urlset sitemap. No xhtml:link — that namespace makes
    Chrome (and some crawlers) treat the file as HTML and show concatenated URLs.
    """
    ET.register_namespace("", SITEMAP_NS)
    urlset = ET.Element(f"{{{SITEMAP_NS}}}urlset")
    seen: set[str] = set()
    for entry in urls:
        loc = str((entry or {}).get("loc") or "").strip()
        if not loc or loc in seen:
            continue
        seen.add(loc)
        url_el = ET.SubElement(urlset, f"{{{SITEMAP_NS}}}url")
        loc_el = ET.SubElement(url_el, f"{{{SITEMAP_NS}}}loc")
        loc_el.text = loc
        lastmod = sitemap_lastmod((entry or {}).get("lastmod"))
        if lastmod:
            lastmod_el = ET.SubElement(url_el, f"{{{SITEMAP_NS}}}lastmod")
            lastmod_el.text = lastmod
    ET.indent(urlset, space="  ")
    body = ET.tostring(urlset, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"


def section_copy(root: Path, route_id: str, lang: str = "en") -> tuple[str, str, str]:
    site = load_json(root / "config" / "site.json", {}) or {}
    seo = site.get("seo") if isinstance(site.get("seo"), dict) else {}
    routes = seo.get("routes") if isinstance(seo.get("routes"), dict) else {}
    page = routes.get(route_id) if isinstance(routes.get(route_id), dict) else {}
    localized = page.get(lang) if isinstance(page.get(lang), dict) else page.get("en")
    if not isinstance(localized, dict):
        localized = seo.get(lang) if isinstance(seo.get(lang), dict) else seo.get("en")
    if not isinstance(localized, dict):
        localized = {}
    title = str(localized.get("title") or site.get("displayName") or "Home").strip() or "Home"
    description = str(localized.get("description") or "").strip()
    image = str(page.get("ogImage") or site.get("ogImage") or "").strip()
    return title, description, image


def section_image_url(base: str, image: str) -> str:
    raw = str(image or "").strip()
    if not raw:
        return ""
    if re.match(r"^https?://", raw, flags=re.IGNORECASE):
        return raw
    return abs_url(base, raw.replace("./", "", 1).lstrip("/"))


def patch_section_head(
    source: str, *, title: str, description: str, canonical: str, image: str = ""
) -> str:
    html_out = source
    html_out = re.sub(
        r"<title>.*?</title>",
        f"<title>{html.escape(title)}</title>",
        html_out,
        count=1,
        flags=re.IGNORECASE | re.DOTALL,
    )
    attr_desc = html.escape(description, quote=True)
    attr_canon = html.escape(canonical, quote=True)
    attr_title = html.escape(title, quote=True)
    replacements = [
        (r'(<meta name="description" content=")[^"]*(")', rf"\g<1>{attr_desc}\g<2>"),
        (r'(<link rel="canonical" href=")[^"]*(")', rf"\g<1>{attr_canon}\g<2>"),
        (r'(<meta property="og:title" content=")[^"]*(")', rf"\g<1>{attr_title}\g<2>"),
        (r'(<meta property="og:description" content=")[^"]*(")', rf"\g<1>{attr_desc}\g<2>"),
        (r'(<meta property="og:url" content=")[^"]*(")', rf"\g<1>{attr_canon}\g<2>"),
        (r'(<meta name="twitter:title" content=")[^"]*(")', rf"\g<1>{attr_title}\g<2>"),
        (r'(<meta name="twitter:description" content=")[^"]*(")', rf"\g<1>{attr_desc}\g<2>"),
    ]
    if image:
        attr_image = html.escape(image, quote=True)
        replacements.extend(
            [
                (r'(<meta property="og:image" content=")[^"]*(")', rf"\g<1>{attr_image}\g<2>"),
                (r'(<meta name="twitter:image" content=")[^"]*(")', rf"\g<1>{attr_image}\g<2>"),
            ]
        )
    for pattern, repl in replacements:
        html_out, n = re.subn(pattern, repl, html_out, count=1, flags=re.IGNORECASE)
        if n != 1:
            raise RuntimeError(f"Could not patch sitemap section head field: {pattern}")
    return html_out


def strip_homepage_jsonld(source: str) -> str:
    return re.sub(
        r'\n?\s*<script type="application/ld\+json" data-homepage-graph>[\s\S]*?</script>',
        "",
        source,
        count=1,
        flags=re.IGNORECASE,
    )


def patch_guide_spa_page(
    source: str,
    *,
    lang: str,
    title: str,
    description: str,
    canonical: str,
    image: str,
    alternates: dict[str, str],
    json_ld: dict,
    article_html: str,
    content_id: str = "",
    en_slug: str = "",
    tr_slug: str = "",
    robots: str | None = None,
) -> str:
    html_out = patch_section_head(
        strip_homepage_jsonld(source),
        title=title,
        description=description,
        canonical=canonical,
        image=image,
    )
    html_out = strip_robots_meta(html_out)
    if content_id:
        html_out = inject_content_identity_attrs(
            html_out,
            content_id=content_id,
            content_kind="guides",
            en_slug=en_slug,
            tr_slug=tr_slug,
        )
    html_out = re.sub(
        r'(<html[^>]*\blang=")[^"]*(")',
        rf"\1{html.escape(lang)}\2",
        html_out,
        count=1,
        flags=re.IGNORECASE,
    )
    html_out = re.sub(
        r'(<meta property="og:type" content=")[^"]*(")',
        r"\1article\2",
        html_out,
        count=1,
        flags=re.IGNORECASE,
    )
    html_out = re.sub(
        r'(<meta property="og:locale" content=")[^"]*(")',
        rf'\1{"tr_TR" if lang == "tr" else "en_US"}\2',
        html_out,
        count=1,
        flags=re.IGNORECASE,
    )
    extras = ['  <meta name="koltigin-share-guide" content="1">']
    if robots:
        extras.append(f'  <meta name="robots" content="{html.escape(robots)}">')
    for code, url in alternates.items():
        extras.append(
            f'  <link rel="alternate" hreflang="{html.escape(code)}" href="{html.escape(url)}">'
        )
    x_default = x_default_url(alternates)
    if x_default:
        extras.append(
            f'  <link rel="alternate" hreflang="x-default" href="{html.escape(x_default)}">'
        )
    extras.append('  <meta property="og:image:width" content="1200">')
    extras.append('  <meta property="og:image:height" content="630">')
    extras.append(json_ld_script(json_ld))
    extras.append(
        f'  <script>try{{localStorage.setItem("siteLang","{html.escape(lang)}");}}catch(e){{}}</script>'
    )
    html_out = html_out.replace("</head>", "\n".join(extras) + "\n</head>", 1)
    html_out = html_out.replace('class="about active"', 'class="about"', 1)
    html_out = html_out.replace('class="guide-page"', 'class="guide-page active"', 1)
    html_out = html_out.replace(
        'navbar-link active" data-nav-link data-nav-page="about" aria-current="page"',
        'navbar-link" data-nav-link data-nav-page="about"',
        1,
    )
    html_out = html_out.replace(
        'navbar-link" data-nav-link data-nav-page="guides">',
        'navbar-link active" data-nav-link data-nav-page="guides" aria-current="page">',
        1,
    )
    html_out, count = re.subn(
        r'(<div class="guide-body blog-post-content" data-guide-content>)[\s\S]*?(</div>)',
        lambda match: f"{match.group(1)}\n{article_html}\n        {match.group(2)}",
        html_out,
        count=1,
    )
    if count != 1:
        html_out = html_out.replace(
            "</body>",
            f'<main class="guide-body blog-post-content" data-guide-content>\n{article_html}\n</main>\n</body>',
            1,
        )
    return html_out


def static_section_content(root: Path, route_id: str) -> str:
    """Render existing public source content for a direct request without JavaScript."""
    if route_id in {"about", "resume"}:
        path = root / "content" / route_id / "en.md"
        if not path.is_file():
            return ""
        _, body = parse_front_matter(path.read_text(encoding="utf-8"))
        # The page's title is already in the shell. Icons are presentation metadata.
        body = re.sub(r"^# .+\n?", "", body, count=1, flags=re.MULTILINE)
        body = re.sub(r"^icon:.*\n?", "", body, flags=re.MULTILINE)
        return markdown_to_html(body)
    if route_id == "projects":
        groups = load_json(root / "projects" / "projects.json", {}) or {}
        items = []
        for projects in groups.values():
            if not isinstance(projects, list):
                continue
            for project in projects:
                if not isinstance(project, dict) or not project.get("name"):
                    continue
                summary = project.get("summary") or ""
                if isinstance(summary, dict):
                    summary = summary.get("en") or ""
                items.append(f'<li><h3>{html.escape(str(project["name"]))}</h3><p>{html.escape(str(summary))}</p></li>')
        return '<ul>' + ''.join(items) + '</ul>' if items else ""
    if route_id == "videos":
        items = []
        for path in sorted((root / "content" / "videos").glob("*.md")):
            meta, _ = parse_front_matter(path.read_text(encoding="utf-8"))
            title = meta.get("title_en") or meta.get("title")
            url = str(meta.get("youtubeUrl") or "")
            if title and re.match(r"^https://(?:www\.)?(?:youtube\.com|youtu\.be)/", url):
                items.append(f'<li><a href="{html.escape(url, quote=True)}">{html.escape(str(title))}</a></li>')
        return '<ul>' + ''.join(items) + '</ul>' if items else ""
    return ""


def write_section_pages(
    root: Path, *, writings: list[dict], guides: list[dict], mode: str
) -> list[str]:
    index_path = root / "index.html"
    if not index_path.is_file():
        return []
    source = index_path.read_text(encoding="utf-8")
    base = origin(root)
    written = []
    for spec in PUBLIC_SECTION_ROUTES:
        if not spec["dir"]:
            continue
        title, description, image = section_copy(root, spec["id"])
        canonical = f"{base}{spec['path']}"
        html_out = patch_section_head(
            strip_homepage_jsonld(source),
            title=title,
            description=description,
            canonical=canonical,
            image=section_image_url(base, image),
        )
        html_out = activate_section_html(html_out, spec["id"])
        if spec["id"] == "guides":
            cards = static_guide_cards(root, guides, mode, lang="en")
            html_out, count = re.subn(
                r'(<ul class="blog-posts-list guides-posts-list" data-guides-index>)[\s\S]*?(</ul>)',
                rf"\1\n{cards}\n            \2",
                html_out,
                count=1,
            )
            if count != 1:
                html_out = html_out.replace(
                    "</body>",
                    f'<main><ul class="blog-posts-list guides-posts-list" data-guides-index>\n{cards}\n</ul></main>\n</body>',
                    1,
                )
        elif spec["id"] == "writings":
            cards = static_writing_cards(root, writings, mode, lang="en")
            html_out, count = re.subn(
                r'(<ul class="blog-posts-list">)[\s\S]*?(</ul>)',
                rf"\1\n{cards}\n            \2",
                html_out,
                count=1,
            )
            if count != 1:
                html_out = html_out.replace(
                    "</body>",
                    f'<main><ul class="blog-posts-list">\n{cards}\n</ul></main>\n</body>',
                    1,
                )
        fallback = static_section_content(root, spec["id"])
        if fallback:
            # Same source content as the interactive view; the parser replaces this fallback.
            if spec["id"] == "projects":
                selector = '<div class="project-groups">'
                html_out = html_out.replace(selector + '</div>', selector + fallback + '</div>', 1)
            elif spec["id"] == "videos":
                # The video parser owns the list, so its first render replaces these links.
                html_out = html_out.replace('<ul class="videos-posts-list"></ul>', '<ul class="videos-posts-list">' + fallback.removeprefix('<ul>').removesuffix('</ul>') + '</ul>', 1)
            else:
                page = spec["id"]
                pattern = rf'(<article class="[^"]+ active" data-page="{page}">[\s\S]*?</header>)'
                html_out = re.sub(pattern, lambda match: match.group(1) + '<section class="seo-static-content blog-post-content">' + fallback + '</section>', html_out, count=1)
        dest = root / spec["dir"] / "index.html"
        write_text(dest, html_out)
        written.append(str(dest.relative_to(root)))
    return written


def plan_dual_publish_destinations(
    writings: list[dict],
    guides: list[dict],
) -> tuple[DestinationRegistry, list[str]]:
    """Preflight all dual-publish output claims before any file mutation.

    Raises DualPublishError if any destination is claimed by two different owners.
    slug == ID for the same owner is a single destination (no duplicate copy).
    """
    destinations = DestinationRegistry()
    localized: list[str] = []
    for item in writings:
        kind = item["kind"]
        item_id = item["id"]
        owner = f"writing:{kind}/{item_id}"
        for lang, data in item["langs"].items():
            legacy_rel = writing_share_path(lang, kind, item_id)
            destinations.claim(legacy_rel, owner)
            locale_slug = str(data.get("slug") or "").strip()
            if locale_slug and locale_slug != item_id:
                localized_rel = writing_share_path(lang, kind, locale_slug)
                destinations.claim(localized_rel, owner)
                localized.append(localized_rel)
    for item in guides:
        item_id = item["id"]
        owner = f"guide:{item_id}"
        for lang, data in item["langs"].items():
            legacy_rel = guide_share_path(lang, item_id)
            destinations.claim(legacy_rel, owner)
            locale_slug = str(data.get("slug") or "").strip()
            if locale_slug and locale_slug != item_id:
                localized_rel = guide_share_path(lang, locale_slug)
                destinations.claim(localized_rel, owner)
                localized.append(localized_rel)
    return destinations, localized


def generate(root: Path, *, public_url_mode: str | None = None) -> dict:
    mode = normalize_mode(public_url_mode)
    localized_mode = is_localized_mode(mode)
    base = origin(root)
    brand = display_name(root)
    avatar_path(root)
    keep: set[Path] = set()
    sitemap_entries = [{"loc": f"{base}{spec['path']}"} for spec in PUBLIC_SECTION_ROUTES]
    created = []
    localized_created: list[str] = []
    og_versions: dict[str, dict[str, str]] = {}
    guide_og_versions: dict[str, dict[str, str]] = {}

    writings = discover_writings(root)
    guides = discover_guides(root)
    # Fail loudly on collisions before writing HTML/PNG/sitemap outputs.
    _destinations, planned_localized = plan_dual_publish_destinations(writings, guides)
    del _destinations  # claims already validated; write loop re-derives paths deterministically

    for item in writings:
        kind = item["kind"]
        item_id = item["id"]
        langs = item["langs"]
        # LOCALIZED (default): primary URLs use persisted locale slugs (slug==ID stays identical).
        # CURRENT_ID: SEO/sitemap stay on stable-ID URLs.
        alternates = writing_alternates(mode, base, kind, item_id, langs)
        en_slug = str((langs.get("en") or {}).get("slug") or "").strip()
        tr_slug = str((langs.get("tr") or {}).get("slug") or "").strip()
        for lang, data in langs.items():
            legacy_rel = writing_share_path(lang, kind, item_id)
            locale_slug = str(data.get("slug") or "").strip()
            localized_rel = None
            if locale_slug and locale_slug != item_id:
                localized_rel = writing_share_path(lang, kind, locale_slug)

            html_path = root / legacy_rel
            og_rel = writing_og_path(lang, kind, item_id)
            og_path = root / og_rel
            cover = resolve_cover(root, data["cover"])
            used_cover = bool(cover and render_cover_png(cover, og_path))
            if not used_cover:
                render_fallback_png(
                    root,
                    og_path,
                    title=data["title"],
                    kicker=kind_label(root, kind, lang),
                    kind=kind,
                    lang=lang,
                    cover_logos=data.get("coverLogos") or [],
                )
            # Primary canonical for this locale under the active mode.
            # In LOCALIZED mode, legacy ID HTML also points at the localized primary URL.
            canonical = alternates[lang]
            if used_cover and cover:
                image = abs_url(base, og_rel)
                cover_src = "/" + str(cover.relative_to(root)).replace("\\", "/")
            else:
                kicker = locale_upper(kind_label(root, kind, lang), lang)
                version = writing_og_version(
                    lang=lang,
                    kind=kind,
                    item_id=item_id,
                    title=data["title"],
                    kicker=kicker,
                    mode="titled",
                    cover_logos=data.get("coverLogos") or [],
                )
                og_versions.setdefault(f"{kind}/{item_id}", {})[lang] = version
                image = with_og_version(abs_url(base, og_rel), version)
                cover_src = with_og_version("/" + og_rel, version)
            article_html = writing_article_section(
                lang=lang,
                title=data["title"],
                body=data.get("body") or "",
                category=kind_label(root, kind, lang),
                date_iso=data.get("date"),
                cover_src=cover_src,
                canonical=canonical,
                brand=brand,
            )
            index_source = (
                (root / "index.html").read_text(encoding="utf-8")
                if (root / "index.html").is_file()
                else ""
            )
            payload = json_ld_payload(
                schema_type="BlogPosting",
                headline=data["title"],
                description=data["description"] or data["title"],
                author=brand,
                image=image,
                url=canonical,
                in_language="tr" if lang == "tr" else "en",
                date_published=data.get("date"),
                date_modified=data.get("updated"),
            )
            detail_kwargs = dict(
                lang=lang,
                title=data["title"],
                description=data["description"] or data["title"],
                canonical=canonical,
                image=image,
                article_html=article_html,
                alternates=alternates,
                content_id=item_id,
                content_kind=kind,
                en_slug=en_slug,
                tr_slug=tr_slug,
                json_ld=payload,
            )
            write_text(html_path, writing_detail_html(index_source, robots=None, **detail_kwargs))
            keep.add(html_path.resolve())
            keep.add(og_path.resolve())
            created.append(legacy_rel)

            if localized_rel:
                localized_path = root / localized_rel
                write_text(
                    localized_path,
                    writing_detail_html(
                        index_source,
                        robots=robots_for_destination(mode, is_extra_localized_copy=True),
                        **detail_kwargs,
                    ),
                )
                keep.add(localized_path.resolve())
                created.append(localized_rel)
                localized_created.append(localized_rel)

            writing_lastmod = data.get("updated") or data.get("date")
            # One primary sitemap loc per content+locale under the active mode.
            sitemap_entries.append(
                {"loc": canonical, "alternates": alternates, "lastmod": writing_lastmod}
            )

    index_source = (root / "index.html").read_text(encoding="utf-8") if (root / "index.html").is_file() else ""

    for item in guides:
        item_id = item["id"]
        langs = item["langs"]
        alternates = guide_alternates(mode, base, item_id, langs)
        en_slug = str((langs.get("en") or {}).get("slug") or "").strip()
        tr_slug = str((langs.get("tr") or {}).get("slug") or "").strip()
        for lang, data in langs.items():
            legacy_rel = guide_share_path(lang, item_id)
            locale_slug = str(data.get("slug") or "").strip()
            localized_rel = None
            if locale_slug and locale_slug != item_id:
                localized_rel = guide_share_path(lang, locale_slug)

            html_path = root / legacy_rel
            og_rel = guide_og_path(lang, item_id)
            og_path = root / og_rel
            cover = resolve_cover(root, data["cover"], guide_id=item_id)
            used_cover = bool(cover and render_cover_png(cover, og_path))
            if not used_cover:
                kicker = "Guide" if lang == "en" else "Rehber"
                render_fallback_png(
                    root,
                    og_path,
                    title=data["title"],
                    kicker=kicker,
                    kind="guide",
                    lang=lang,
                    cover_logos=data.get("coverLogos") or [],
                )
            canonical = alternates[lang]
            if used_cover:
                image = abs_url(base, og_rel)
            else:
                version = guide_og_version(
                    lang=lang,
                    item_id=item_id,
                    title=data["title"],
                    kicker=kicker,
                    cover_logos=data.get("coverLogos") or [],
                )
                guide_og_versions.setdefault(item_id, {})[lang] = version
                image = with_og_version(abs_url(base, og_rel), version)
            payload = json_ld_payload(
                schema_type="TechArticle",
                headline=data["title"],
                description=data["description"] or data["title"],
                author=brand,
                image=image,
                url=canonical,
                in_language="tr" if lang == "tr" else "en",
                date_published=data.get("date"),
                date_modified=data.get("updated"),
            )
            guide_kwargs = dict(
                lang=lang,
                title=data["title"],
                description=data["description"] or data["title"],
                canonical=canonical,
                image=image,
                alternates=alternates,
                json_ld=payload,
                article_html=guide_article_html(lang=lang, body=data.get("body") or ""),
                content_id=item_id,
                en_slug=en_slug,
                tr_slug=tr_slug,
            )
            if index_source:
                write_text(
                    html_path,
                    patch_guide_spa_page(index_source, robots=None, **guide_kwargs),
                )
            keep.add(html_path.resolve())
            keep.add(og_path.resolve())
            created.append(legacy_rel)

            if localized_rel and index_source:
                localized_path = root / localized_rel
                write_text(
                    localized_path,
                    patch_guide_spa_page(
                        index_source,
                        robots=robots_for_destination(mode, is_extra_localized_copy=True),
                        **guide_kwargs,
                    ),
                )
                keep.add(localized_path.resolve())
                created.append(localized_rel)
                localized_created.append(localized_rel)

            guide_lastmod = data.get("updated") or data.get("date")
            sitemap_entries.append(
                {"loc": canonical, "alternates": alternates, "lastmod": guide_lastmod}
            )

    if sorted(localized_created) != sorted(planned_localized):
        raise DualPublishError(
            "localized dual-publish output drifted from preflight plan: "
            f"planned={len(planned_localized)} wrote={len(localized_created)}"
        )

    versions_path = root / "content" / "og-versions.json"
    write_text(
        versions_path,
        json.dumps(
            {"writings": og_versions, "guides": guide_og_versions},
            indent=2,
            ensure_ascii=False,
        ) + "\n",
    )
    try:
        url_map_path = write_url_map(root)
    except UrlMapError as exc:
        raise RuntimeError(f"url-map validation failed: {exc}") from exc
    keep.add(url_map_path.resolve())

    localized_manifest = {
        "version": 1,
        "phase": 4 if localized_mode else 3,
        "public_url_mode": mode,
        "comment": (
            "Generator-owned dual-publish localized destinations. "
            "Stable-ID pages are not listed. Stale entries are pruned via keep-set. "
            f"SEO/discovery mode={mode} (Phase 4B default LOCALIZED; redirects remain off)."
        ),
        "paths": sorted(localized_created),
    }
    localized_manifest_path = root / LOCALIZED_MANIFEST_REL
    write_text(
        localized_manifest_path,
        json.dumps(localized_manifest, indent=2, ensure_ascii=False) + "\n",
    )
    keep.add(localized_manifest_path.resolve())

    sitemap_path = root / "sitemap.xml"
    write_text(sitemap_path, sitemap_xml(base, sitemap_entries))
    keep.add(sitemap_path.resolve())
    for spec in PUBLIC_SECTION_ROUTES:
        if spec["dir"]:
            keep.add((root / spec["dir"] / "index.html").resolve())
    section_pages = write_section_pages(root, writings=writings, guides=guides, mode=mode)
    removed = prune_generated(
        root,
        keep,
        [
            root / "writings",
            root / "guide",
            root / "guides",
            root / "assets/images/og",
        ],
    )
    return {
        "created": created + section_pages,
        "localized": localized_created,
        "removed": removed,
        "sitemap": str(sitemap_path.relative_to(root)),
        "url_map": str(url_map_path.relative_to(root)),
        "localized_manifest": str(localized_manifest_path.relative_to(root)),
        "public_url_mode": mode,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument(
        "--public-url-mode",
        default=DEFAULT_MODE,
        choices=["CURRENT_ID", "LOCALIZED"],
        help="SEO/public URL mode. Default LOCALIZED is Phase 4B production behavior.",
    )
    args = parser.parse_args()
    root = Path(args.root).resolve()
    try:
        result = generate(root, public_url_mode=args.public_url_mode)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"generate-share failed: {exc}\n")
        return 1
    sys.stdout.write(
        f"generate-share wrote {len(result['created'])} pages "
        f"({len(result.get('localized') or [])} localized dual-publish), "
        f"mode={result.get('public_url_mode')}, "
        f"removed {len(result['removed'])} stale files\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
