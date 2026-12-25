'use strict';

function publicPath(path) {
  return window.KolTiginRouter ? window.KolTiginRouter.publicPath(path) : String(path || '').replace(/^\.\//, '/');
}

class BlogParser {
  constructor() {
    this.items = [];
    this.filter = 'all';
    this.currentItem = null;
    this.section = document.querySelector('.blog[data-page="blog"]');
    this.view = this.section?.querySelector('[data-writings-view]');
    this.filterNav = this.section?.querySelector('[data-writings-filter]');
    this.typeList = [];
    this.kinds = {};
    this.ogVersions = {};
  }

  t(key, fallback) {
    return window.KolTiginI18n ? window.KolTiginI18n.t(key, null, fallback) : fallback || key;
  }

  localeUpper(text, lang) {
    const raw = String(text || '');
    if (lang === 'tr') return raw.replace(/i/g, 'İ').replace(/ı/g, 'I').toUpperCase();
    return raw.toUpperCase();
  }

  writingOgCanonical({ lang, kind, id, title = '', kicker = '', mode = 'titled' }) {
    return ['og-v2', lang || '', kind || '', id || '', title || '', kicker || '', mode || 'titled'].join('\n');
  }

  async writingOgVersion(fields) {
    const cryptoObj = globalThis.crypto;
    if (!cryptoObj || !cryptoObj.subtle) return '';
    const digest = await cryptoObj.subtle.digest('SHA-256', new TextEncoder().encode(this.writingOgCanonical(fields)));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, '0')).join('').slice(0, 12);
  }

  ogKicker(kind, lang) {
    const type = (this.typeList || []).find((row) => row && row.id === kind);
    const labels = type && type.label;
    const label = labels && typeof labels === 'object'
      ? String(labels[lang] || labels.en || kind)
      : String(this.kindMeta(kind).card || kind);
    return this.localeUpper(label, lang);
  }

  async readOgVersions() {
    try {
      const response = await fetch(publicPath('./content/og-versions.json'), { cache: 'no-store' });
      if (!response.ok) return {};
      const data = await response.json();
      return data && data.writings && typeof data.writings === 'object' ? data.writings : {};
    } catch {
      return {};
    }
  }

  loc(value, fallback) {
    if (window.KolTiginI18n && typeof window.KolTiginI18n.localized === 'function') {
      const text = window.KolTiginI18n.localized(value);
      if (text) return text;
    }
    return fallback || '';
  }

  applyKindLabels() {
    const lang = (window.KolTiginI18n && window.KolTiginI18n.language) || 'en';
    this.typeList.forEach((type) => {
      const id = type.id;
      const fallbackCard = id === 'articles' ? 'Article' : id === 'notes' ? 'Technical Note' : id === 'social' ? 'X Post' : this.loc(type.label, id);
      const fallbackFilter = id === 'articles' ? 'Articles' : id === 'notes' ? 'Technical Notes' : id === 'social' ? 'X Posts' : this.loc(type.filter || type.label, id);
      this.kinds[id] = {
        ...type,
        id,
        icon: type.icon || 'document-text-outline',
        mode: type.mode || (id === 'social' ? 'external' : 'internal'),
        label: this.loc(type.filter, this.t(`writings.filters.${id}`, fallbackFilter)),
        card: this.loc(type.label, this.t(`writings.card.${id}`, fallbackCard)),
        cta: this.loc(type.cta, id === 'social' ? this.t('writings.viewOnX', 'View on X →') : this.t('writings.read', 'Read →'))
      };
    });
    void lang;
  }

  isExternal(item) {
    const meta = this.kindMeta(item && item.kind);
    return meta.mode === 'external' && Boolean(item && item.externalUrl);
  }

  async init() {
    if (!this.section || !this.view) return;
    if (window.KolTiginI18n && window.KolTiginI18n.ready) {
      await window.KolTiginI18n.ready;
    }
    this.applyKindLabels();
    this.bindUi();
    this.wrapActivatePage();
    this.bindHash();
    if (window.KolTiginUrlMap?.load) await window.KolTiginUrlMap.load().catch(() => {});
    if (!this.section.classList.contains('active')) return;
    await this.loadItems();
    if (this.publicWritingPath()) {
      this.filterNav?.setAttribute('hidden', '');
      this.bindCoverFallbacks();
      if (window.KolTiginShareActions) window.KolTiginShareActions.bind(this.view);
      return;
    }
    if (window.location.hash.startsWith('#/yazilar/')) this.openFromHash();
    else this.renderList();
  }

  wrapActivatePage() {
    const original = window.activatePage;
    if (typeof original !== 'function' || original._writingsWrapped) return;
    this.activateOriginal = original;

    const wrapped = (pageName, options) => {
      if (pageName === 'blog') {
        history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
      } else if (window.location.hash.startsWith('#/yazilar')) {
        history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
      }
      original(pageName, options);
      if (pageName === 'blog' && !this.publicWritingPath()) {
        this.loadItems().then(() => this.renderList());
      }
    };
    wrapped._writingsWrapped = true;
    window.activatePage = wrapped;
  }

  bindHash() {
    window.addEventListener('hashchange', () => {
      if (window.location.hash.startsWith('#/yazilar/')) this.openFromHash();
    });
  }

  publicWritingPath() {
    return window.KolTiginRouter ? window.KolTiginRouter.parseWritingPath(window.location.pathname) : null;
  }

  async openFromHash() {
    if (window.KolTiginUrlMap?.load) await window.KolTiginUrlMap.load().catch(() => {});
    const match = window.location.hash.match(/^#\/yazilar\/([a-z0-9]+(?:-[a-z0-9]+)*)\/([^/]+)$/i);
    if (!match) return;
    const kind = match[1];
    const key = decodeURIComponent(match[2]);
    const router = window.KolTiginRouter;
    const dest = router ? router.writingPublicPath(this.contentLang(), kind, key) : `/writings/${this.contentLang()}/${kind}/${key}/`;
    window.location.replace(dest);
  }

  bindUi() {
    this.filterNav?.addEventListener('click', (event) => {
      const button = event.target.closest('[data-writings-kind]');
      if (!button) return;
      this.filter = button.dataset.writingsKind || 'all';
      this.updateFilterButtons();
      this.renderList();
    });

    this.view.addEventListener('click', (event) => {
      const back = event.target.closest('[data-writings-back]');
      if (back) {
        if (back.tagName === 'A' && back.getAttribute('href')) return;
        event.preventDefault();
        this.showList();
        return;
      }

      const open = event.target.closest('[data-writings-open]');
      if (open) {
        return;
      }
    });

    this.view.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-copy-code]');
      if (!button) return;
      const code = button.closest('.guide-code-wrap')?.querySelector('code')?.textContent || '';
      try {
        await navigator.clipboard.writeText(code);
      } catch {
        const field = document.createElement('textarea');
        field.value = code;
        document.body.appendChild(field);
        field.select();
        document.execCommand('copy');
        field.remove();
      }
      button.textContent = this.t('writings.copied', 'Copied');
      window.setTimeout(() => {
        button.textContent = this.t('writings.copy', 'Copy');
      }, 1400);
    });
  }

  bindCoverFallbacks() {
    this.view.querySelectorAll('.writings-cover img, .writings-detail-cover img').forEach((img) => {
      const fail = () => this.replaceBrokenCover(img);
      img.addEventListener('error', fail);
      if (img.complete && !img.naturalWidth) fail();
    });
  }

  replaceBrokenCover(img) {
    const detailCover = img.closest('.writings-detail-cover');
    const wrap = img.closest('.writings-cover') || detailCover;
    const itemId = wrap?.dataset.coverFor;
    const item = this.items.find((entry) => entry.id === itemId) || this.currentItem;
    if (!wrap || !item) {
      img.remove();
      return;
    }
    const extra = detailCover ? 'writings-detail-cover' : '';
    if (!this.hasCover(item)) return;
    const holder = document.createElement('div');
    holder.innerHTML = this.coverFallback(item, extra).trim();
    const fallback = holder.firstElementChild;
    if (fallback) wrap.replaceWith(fallback);
  }

  escapeHtml(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  parseFrontMatter(text) {
    const match = String(text || '').match(/^---\s*\n([\s\S]*?)\n---\s*\n?([\s\S]*)$/);
    if (!match) return { metadata: {}, body: String(text || '') };

    const metadata = {};
    match[1].split('\n').forEach((line) => {
      const colonIndex = line.indexOf(':');
      if (colonIndex < 0) return;
      const key = line.slice(0, colonIndex).trim();
      let value = line.slice(colonIndex + 1).trim();
      if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      }
      if (value === 'true') metadata[key] = true;
      else if (value === 'false') metadata[key] = false;
      else metadata[key] = value;
    });

    return { metadata, body: match[2] };
  }

  parseInline(text) {
    let html = this.escapeHtml(text);
    html = html.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, href) => (
      `<img src="${this.escapeHtml(href.trim())}" alt="${this.escapeHtml(alt)}" loading="lazy">`
    ));
    html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
    html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, href) => {
      const trimmed = href.trim();
      const safeHref = this.escapeHtml(trimmed);
      const external = /^https?:\/\//i.test(trimmed)
        ? ' target="_blank" rel="noopener noreferrer"'
        : '';
      return `<a href="${safeHref}"${external}>${label}</a>`;
    });
    html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/(^|[\s(])(https?:\/\/[^\s<]+)/g, (_, prefix, url) => {
      const clean = url.replace(/[).,;]+$/, '');
      return `${prefix}<a href="${this.escapeHtml(clean)}" target="_blank" rel="noopener noreferrer">${this.escapeHtml(clean)}</a>`;
    });
    return html;
  }

  parseMarkdown(markdown) {
    const lines = String(markdown || '').replace(/\r\n/g, '\n').split('\n');
    const html = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      if (/^```/.test(line)) {
        const lang = line.replace(/^```/, '').trim();
        const code = [];
        i += 1;
        while (i < lines.length && !/^```/.test(lines[i])) {
          code.push(lines[i]);
          i += 1;
        }
        i += 1;
        html.push(this.renderCodeBlock(code.join('\n'), lang));
        continue;
      }

      if (/^#{1,6} /.test(line)) {
        const level = line.match(/^#+/)[0].length;
        html.push(`<h${level}>${this.parseInline(line.slice(level + 1))}</h${level}>`);
        i += 1;
        continue;
      }

      if (/^(-{3,}|_{3,})$/.test(line.trim())) {
        html.push('<hr>');
        i += 1;
        continue;
      }

      if (/^>\s?/.test(line)) {
        const quote = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) {
          quote.push(lines[i].replace(/^>\s?/, ''));
          i += 1;
        }
        html.push(`<blockquote><p>${this.parseInline(quote.join(' '))}</p></blockquote>`);
        continue;
      }

      if (/^[-*] /.test(line) || /^\d+\. /.test(line)) {
        const ordered = /^\d+\. /.test(line);
        const items = [];
        while (i < lines.length && (ordered ? /^\d+\. /.test(lines[i]) : /^[-*] /.test(lines[i]))) {
          items.push(`<li>${this.parseInline(lines[i].replace(/^(?:[-*]|\d+\.)\s/, ''))}</li>`);
          i += 1;
        }
        html.push(ordered ? `<ol>${items.join('')}</ol>` : `<ul>${items.join('')}</ul>`);
        continue;
      }

      if (!line.trim()) {
        i += 1;
        continue;
      }

      const paragraph = [];
      const table = window.KolTiginGuideMarkdown?.readTable(lines, i, (cell) => this.parseInline(cell));
      if (table) {
        html.push(table.html);
        i = table.next;
        continue;
      }
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^#{1,6} /.test(lines[i]) &&
        !/^```/.test(lines[i]) &&
        !/^>\s?/.test(lines[i]) &&
        !/^[-*] /.test(lines[i]) &&
        !/^\d+\. /.test(lines[i]) &&
        !/^(-{3,}|_{3,})$/.test(lines[i].trim())
      ) {
        paragraph.push(lines[i]);
        i += 1;
      }
      html.push(`<p>${this.parseInline(paragraph.join(' '))}</p>`);
    }

    return html.join('\n');
  }

  renderCodeBlock(code, lang) {
    const language = this.escapeHtml(lang || 'text');
    return `
      <div class="guide-code-wrap">
        <div class="guide-code-meta">
          <span>${language}</span>
          <button type="button" class="guide-copy-btn" data-copy-code>${this.t('writings.copy', 'Copy')}</button>
        </div>
        <pre><code>${this.escapeHtml(code)}</code></pre>
      </div>
    `;
  }

  formatDate(dateString) {
    const date = this.parseDate(dateString);
    if (!date) return '';
    const locale = window.KolTiginI18n && window.KolTiginI18n.language === 'en' ? 'en-GB' : 'tr-TR';
    return date.toLocaleDateString(locale, { year: 'numeric', month: 'long', day: 'numeric' });
  }

  parseDate(value) {
    const raw = String(value || '').trim();
    let year;
    let month;
    let day;
    const iso = raw.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    const euro = raw.match(/^(\d{1,2})[./](\d{1,2})[./](\d{4})$/);
    if (iso) {
      year = Number(iso[1]);
      month = Number(iso[2]);
      day = Number(iso[3]);
    } else if (euro) {
      day = Number(euro[1]);
      month = Number(euro[2]);
      year = Number(euro[3]);
    } else {
      return null;
    }
    if (!year || month < 1 || month > 12 || day < 1 || day > 31) return null;
    return new Date(year, month - 1, day, 12, 0, 0);
  }

  excerptFromBody(markdown) {
    const chunks = [];
    let inCode = false;
    for (const line of String(markdown || '').split('\n')) {
      const trimmed = line.trim();
      if (/^```/.test(trimmed)) {
        inCode = !inCode;
        continue;
      }
      if (inCode) continue;
      if (!trimmed) {
        if (chunks.length) break;
        continue;
      }
      if (/^#{1,6}\s/.test(trimmed) || /^!\[/.test(trimmed) || /^<img\b/i.test(trimmed)) {
        if (chunks.length) break;
        continue;
      }
      const stripped = trimmed.replace(/^[-*]\s+/, '').replace(/^\d+\.\s+/, '').replace(/[*_`>#]+/g, '');
      if (!stripped) continue;
      chunks.push(stripped);
      if (chunks.join(' ').length >= 160) break;
    }
    let text = chunks.join(' ').trim();
    if (text.length > 160) text = `${text.slice(0, 157).trim()}…`;
    return text;
  }

  coverSrc(cover) {
    const value = String(cover || '').trim();
    if (!value) return '';
    if (/^https?:\/\//i.test(value) || value.startsWith('./') || value.startsWith('../') || value.startsWith('assets/') || value.startsWith('/')) {
      return encodeURI(publicPath(value.startsWith('assets/') ? `./${value}` : value));
    }
    return encodeURI(publicPath(`./assets/images/blog/${value.replace(/^\/+/, '')}`));
  }

  hasCover(item) {
    const value = String(item?.cover || '').trim().toLowerCase();
    if (!value || value === 'null' || value === 'none' || value === 'false') return false;
    return Boolean(this.coverSrc(item.cover));
  }

  kindMeta(kind) {
    return this.kinds[kind] || { id: kind, icon: 'document-text-outline', mode: 'internal', label: kind, card: kind, cta: this.t('writings.read', 'Read →') };
  }

  categoryLabel(item) {
    if (this.isExternal(item) && item.thread) return this.t('writings.card.thread', 'X Thread');
    return this.kindMeta(item.kind).card;
  }

  filesFromManifest(entry, lang) {
    if (entry && typeof entry === 'object' && !Array.isArray(entry)) {
      return Array.isArray(entry[lang]) ? entry[lang] : [];
    }
    if (Array.isArray(entry)) return entry;
    return [];
  }

  async readIndex() {
    const lang = (window.KolTiginI18n && window.KolTiginI18n.language) || 'en';
    const fallbackTypes = [
      { id: 'articles', mode: 'internal', icon: 'document-text-outline' },
      { id: 'notes', mode: 'internal', icon: 'code-slash-outline' },
      { id: 'social', mode: 'external', icon: 'logo-twitter' }
    ];
    try {
      const response = await fetch(publicPath('./content/index.json'), { cache: 'no-store' });
      if (!response.ok) return { types: fallbackTypes, files: {}, lang };
      const data = await response.json();
      const types = Array.isArray(data.types) && data.types.length
        ? data.types.filter((item) => item && item.id)
        : fallbackTypes;
      const files = {};
      types.forEach((type) => {
        files[type.id] = this.filesFromManifest(data[type.id], lang);
      });
      ['articles', 'notes', 'social'].forEach((kind) => {
        if (!files[kind]) files[kind] = this.filesFromManifest(data[kind], lang);
      });
      return { types, files, lang };
    } catch {
      return { types: fallbackTypes, files: {}, lang };
    }
  }

  uniqueFiles(files) {
    return [...new Set((files || []).filter((name) => /\.md$/i.test(String(name))))];
  }

  async loadItems() {
    const index = await this.readIndex();
    this.ogVersions = await this.readOgVersions();
    const loaded = [];
    const lang = index.lang || 'en';
    this.typeList = index.types || [];
    this.applyKindLabels();

    for (const kind of Object.keys(index.files || {})) {
      const files = this.uniqueFiles(index.files[kind]);
      for (const file of files) {
        try {
          const response = await fetch(publicPath(`./content/${kind}/${lang}/${file}`), { cache: 'no-store' });
          if (!response.ok) continue;
          const raw = await response.text();
          const { metadata, body } = this.parseFrontMatter(raw);
          const stableId = String(file.replace(/\.md$/i, '')).trim();
          const publicSlug = String(metadata.slug || '').trim();
          const legacyAliases = String(metadata.aliases || '')
            .split(',')
            .map((part) => part.trim())
            .filter(Boolean);
          const cover = String(metadata.cover || metadata.image || '').trim();
          loaded.push({
            id: `${kind}/${stableId}`,
            kind,
            file,
            // Phase 2: `slug` remains the stable ID for backward-compatible callers/hrefs.
            slug: stableId,
            stableId,
            publicSlug,
            legacySlug: publicSlug,
            legacyAliases,
            title: metadata.title || stableId,
            date: metadata.date || '',
            summary: metadata.summary || metadata.excerpt || this.excerptFromBody(body),
            cover,
            externalUrl: metadata.externalUrl || '',
            platform: String(metadata.platform || (this.kindMeta(kind).mode === 'external' ? 'x' : '')).toLowerCase(),
            thread: metadata.thread === true || metadata.thread === 'true',
            body
          });
        } catch (error) {
          console.warn(`Could not load writing: ${kind}/${file}`, error);
        }
      }
    }

    for (const item of loaded) {
      if (this.hasCover(item) || this.isExternal(item)) continue;
      const loc = lang === 'tr' ? 'tr' : 'en';
      const key = `${item.kind}/${item.stableId || item.slug}`;
      item.ogVersion = (this.ogVersions[key] && this.ogVersions[key][loc]) || '';
    }

    loaded.sort((a, b) => {
      const order = window.KolTiginContentOrder;
      if (order && typeof order.compareByPublicationDate === 'function') {
        return order.compareByPublicationDate(a, b, { dateKeys: ['date'], idKeys: ['id', 'slug'] });
      }
      const left = this.parseDate(a.date)?.getTime() || 0;
      const right = this.parseDate(b.date)?.getTime() || 0;
      if (right !== left) return right - left;
      return String(a.id).localeCompare(String(b.id), 'en');
    });

    this.items = loaded;
  }

  filteredItems() {
    if (this.filter === 'all') return this.items;
    return this.items.filter((item) => item.kind === this.filter);
  }

  renderFilters() {
    if (!this.filterNav) return;
    const visible = this.typeList.filter((type) => this.items.some((item) => item.kind === type.id));
    if (this.filter !== 'all' && !visible.some((type) => type.id === this.filter)) this.filter = 'all';
    const buttons = [
      { id: 'all', label: this.t('writings.filters.all', 'All') },
      ...visible.map((type) => ({ id: type.id, label: this.kindMeta(type.id).label }))
    ];
    this.filterNav.innerHTML = buttons.map((button) => {
      const active = button.id === this.filter;
      return `<button type="button" class="writings-filter-btn${active ? ' is-active' : ''}" data-writings-kind="${this.escapeHtml(button.id)}" aria-pressed="${active ? 'true' : 'false'}">${this.escapeHtml(button.label)}</button>`;
    }).join('');
  }

  updateFilterButtons() {
    this.renderFilters();
  }

  coverAuthorName() {
    const site = window.KolTiginI18n && window.KolTiginI18n.site;
    return String((site && site.displayName) || '').trim();
  }

  coverAuthorAvatarSrc() {
    const site = window.KolTiginI18n && window.KolTiginI18n.site;
    const raw = String((site && site.avatar) || '').trim();
    if (!raw) return '';
    if (/^(https?:|data:)/i.test(raw)) return raw;
    return publicPath(raw);
  }

  coverFallbackSignature() {
    return `
      <div class="cover-fallback-signature">
        <img class="cover-fallback-avatar" src="${this.escapeHtml(this.coverAuthorAvatarSrc())}" alt="" width="42" height="42">
        <span class="cover-fallback-divider" aria-hidden="true"></span>
        <span class="cover-fallback-author">${this.escapeHtml(this.coverAuthorName())}</span>
      </div>
    `;
  }

  coverFallback(item, extraClass = '') {
    const kind = this.kindMeta(item.kind);
    const title = item.title || this.categoryLabel(item);
    return `
      <div class="blog-banner-box writings-cover writings-cover-fallback ${extraClass}" aria-hidden="true">
        <div class="cover-fallback">
          <ion-icon name="${kind.icon}" aria-hidden="true"></ion-icon>
          <span class="cover-fallback-title">${this.escapeHtml(title)}</span>
          <span class="cover-fallback-kind">${this.escapeHtml(this.categoryLabel(item))}</span>
        </div>
        ${this.coverFallbackSignature()}
      </div>
    `;
  }

  generatedCoverSrc(item) {
    const loc = this.contentLang();
    const kind = String(item?.kind || '').trim();
    const slug = String(item?.slug || '').trim();
    if (!kind || !slug) return '';
    const key = `${kind}/${slug}`;
    const version = (this.ogVersions[key] && this.ogVersions[key][loc]) || item.ogVersion || '';
    const src = publicPath(`./assets/images/og/writings/${loc}/${kind}/${slug}.png`);
    return version ? `${src}${src.includes('?') ? '&' : '?'}v=${encodeURIComponent(version)}` : src;
  }

  coverMarkup(item) {
    if (this.hasCover(item)) {
      return `
      <figure class="blog-banner-box writings-cover" data-cover-for="${this.escapeHtml(item.id)}">
        <img src="${this.escapeHtml(this.coverSrc(item.cover))}" alt="${this.escapeHtml(item.title)}" loading="lazy" decoding="async">
      </figure>
    `;
    }
    if (!this.isExternal(item) && this.generatedCoverSrc(item)) {
      return `
      <figure class="blog-banner-box writings-cover" data-cover-for="${this.escapeHtml(item.id)}">
        <img src="${this.escapeHtml(this.generatedCoverSrc(item))}" alt="${this.escapeHtml(item.title)}" loading="lazy" decoding="async">
      </figure>
    `;
    }
    return this.coverFallback(item);
  }

  cardAction(item) {
    const meta = this.kindMeta(item.kind);
    if (this.isExternal(item)) {
      return `<span class="writings-card-cta">${this.escapeHtml(meta.cta || this.t('writings.viewOnX', 'View on X →'))}</span>`;
    }
    return `<span class="writings-card-cta">${this.t('writings.read', 'Read →')}</span>`;
  }

  createCard(item) {
    const dateLabel = this.formatDate(item.date);
    const meta = [
      this.categoryLabel(item),
      dateLabel
    ].filter(Boolean).join(' · ');

    const isExternal = this.isExternal(item);
    const loc = this.contentLang();
    const stableId = item.stableId || item.slug;
    // Mode-aware: LOCALIZED (default) uses locale slugs; CURRENT_ID keeps ID hrefs.
    const href = isExternal
      ? this.escapeHtml(item.externalUrl)
      : (window.KolTiginRouter && typeof window.KolTiginRouter.writingPublicPath === 'function'
        ? (window.KolTiginRouter.getPublicUrlMode() === 'LOCALIZED' && item.publicSlug
          ? window.KolTiginRouter.writingLocalizedPublicPath(loc, item.kind, item.publicSlug)
          : window.KolTiginRouter.writingPublicPath(loc, item.kind, stableId))
        : `/writings/${loc}/${encodeURIComponent(item.kind)}/${encodeURIComponent(stableId)}/`);
    const extra = isExternal
      ? ' target="_blank" rel="noopener noreferrer"'
      : '';

    return `
      <li class="blog-post-item">
        <a class="writings-card" href="${href}"${extra}>
          ${this.coverMarkup(item)}
          <div class="blog-content">
            <div class="blog-meta">
              <p class="blog-category">${this.escapeHtml(meta)}</p>
            </div>
            <h3 class="h3 blog-item-title">${this.escapeHtml(item.title)}</h3>
            ${item.summary ? `<p class="blog-text">${this.escapeHtml(item.summary)}</p>` : ''}
            ${this.cardAction(item)}
          </div>
        </a>
      </li>
    `;
  }

  renderList() {
    this.currentItem = null;
    this.filterNav?.removeAttribute('hidden');
    this.updateFilterButtons();

    const items = this.filteredItems();
    const empty = items.length
      ? ''
      : `<p class="writings-empty">${this.t('writings.empty', 'No content in this category yet.')}</p>`;

    this.view.innerHTML = `
      <section class="blog-posts">
        <ul class="blog-posts-list">${items.map((item) => this.createCard(item)).join('')}</ul>
        ${empty}
      </section>
    `;
    this.bindCoverFallbacks();
  }

  showList() {
    this.filterNav?.removeAttribute('hidden');
    const hash = '#/yazilar';
    if (window.location.hash !== hash && window.location.hash.startsWith('#/yazilar')) {
      history.replaceState(null, '', `${window.location.pathname}${window.location.search}${hash}`);
    }
    this.renderList();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  showItem(id) {
    const item = this.items.find((entry) => (
      entry.id === id
      || `${entry.kind}/${entry.slug}` === id
      || (entry.legacySlug && `${entry.kind}/${entry.legacySlug}` === id)
      || (entry.legacySlug && entry.legacySlug === id)
      || (Array.isArray(entry.legacyAliases) && entry.legacyAliases.some((alias) => (
        `${entry.kind}/${alias}` === id || alias === id
      )))
      || entry.slug === id
    )) || this.items.find((entry) => {
      const parts = String(id || '').split('/');
      const slug = parts.length > 1 ? parts.slice(1).join('/') : parts[0];
      return entry.slug === slug
        || (entry.legacySlug && entry.legacySlug === slug)
        || (Array.isArray(entry.legacyAliases) && entry.legacyAliases.includes(slug));
    });
    if (!item) {
      this.showList();
      return;
    }
    if (this.isExternal(item)) {
      if (item.externalUrl) window.open(item.externalUrl, '_blank', 'noopener,noreferrer');
      return;
    }

    this.currentItem = item;
    this.filterNav?.setAttribute('hidden', '');
    const hash = `#/yazilar/${item.kind}/${encodeURIComponent(item.slug)}`;
    if (window.location.hash !== hash) {
      history.replaceState(null, '', `${window.location.pathname}${window.location.search}${hash}`);
    }

    const dateLabel = this.formatDate(item.date);
    const meta = [this.categoryLabel(item), dateLabel].filter(Boolean).join(' · ');
    const cover = this.hasCover(item)
      ? `<figure class="writings-detail-cover" data-cover-for="${this.escapeHtml(item.id)}">
           <img src="${this.escapeHtml(this.coverSrc(item.cover))}" alt="${this.escapeHtml(item.title)}" loading="lazy" decoding="async">
         </figure>`
      : `<figure class="writings-detail-cover" data-cover-for="${this.escapeHtml(item.id)}">
           <img src="${this.escapeHtml(this.generatedCoverSrc(item))}" alt="${this.escapeHtml(item.title)}" loading="lazy" decoding="async">
         </figure>`;

    this.view.innerHTML = `
      <section class="blog-post-detail">
        <div class="writing-detail-toolbar">
          <button type="button" class="back-btn" data-writings-back>
            <ion-icon name="arrow-back-outline" aria-hidden="true"></ion-icon>
            <span>${this.t('writings.back', 'Back to writings')}</span>
          </button>
        </div>
        <header class="blog-post-header writing-intro-sticky">
          <div class="blog-post-meta">
            <p class="blog-category">${this.escapeHtml(meta)}</p>
          </div>
          <h2 class="h2 writings-detail-title">${this.escapeHtml(item.title)}</h2>
          ${this.shareMarkup(item)}
        </header>
        ${cover}
        <div class="blog-post-content">
          ${this.parseMarkdown(item.body)}
        </div>
        ${this.shareMarkup(item)}
      </section>
    `;
    this.bindCoverFallbacks();
    if (window.KolTiginShareActions) window.KolTiginShareActions.bind(this.view);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  contentLang() {
    const lang = window.KolTiginI18n && window.KolTiginI18n.language;
    return lang === 'tr' ? 'tr' : 'en';
  }

  shareMarkup(item) {
    if (!window.KolTiginShareActions) return '';
    return window.KolTiginShareActions.render({
      title: item.title,
      url: window.KolTiginShareActions.writingShareUrl(this.contentLang(), item.kind, item.slug)
    });
  }

}

window.BlogParser = BlogParser;

document.addEventListener('DOMContentLoaded', () => {
  window.blogParser = new BlogParser();
  window.blogParser.init();
});

if (window.KolTiginI18n) {
  window.KolTiginI18n.onChange(async () => {
    if (!window.blogParser) return;
    window.blogParser.applyKindLabels();
    const parsed = window.blogParser.publicWritingPath();
    if (parsed) {
      const stableId = window.KolTiginRouter && window.KolTiginRouter.writingStableIdFromRoute
        ? (window.KolTiginRouter.writingStableIdFromRoute(parsed) || parsed.id)
        : parsed.id;
      const dest = window.KolTiginRouter
        ? window.KolTiginRouter.writingPublicPath(window.blogParser.contentLang(), parsed.kind, stableId)
        : `/writings/${window.blogParser.contentLang()}/${parsed.kind}/${stableId}/`;
      const current = window.KolTiginRouter
        ? window.KolTiginRouter.normalizePath(window.location.pathname)
        : window.location.pathname;
      const next = window.KolTiginRouter ? window.KolTiginRouter.normalizePath(dest) : dest;
      if (current !== next) window.location.replace(dest);
      return;
    }
    if (!window.blogParser.section.classList.contains('active')) return;
    const openId = window.blogParser.currentItem && window.blogParser.currentItem.id;
    await window.blogParser.loadItems();
    if (openId) window.blogParser.showItem(openId);
    else window.blogParser.renderList();
  });
}
