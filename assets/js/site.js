'use strict';

const SOCIAL_BRAND_SVG = {
  farcaster: `<svg class="social-brand-icon" viewBox="0 0 1000 1000" aria-hidden="true" focusable="false">
                <path d="M257.778 155.556H742.222V844.445H671.111V528.889H670.414C662.554 441.677 589.258 373.333 500 373.333C410.742 373.333 337.446 441.677 329.586 528.889H328.889V844.445H257.778V155.556Z"/>
                <path d="M128.889 253.333L157.778 351.111H182.222V746.667C169.949 746.667 160 756.616 160 768.889V795.556H155.556C143.283 795.556 133.333 805.505 133.333 817.778V844.445H382.222V817.778C382.222 805.505 372.273 795.556 360 795.556H355.556V768.889C355.556 756.616 345.606 746.667 333.333 746.667H306.667V253.333H128.889Z"/>
                <path d="M675.556 746.667C663.283 746.667 653.333 756.616 653.333 768.889V795.556H648.889C636.616 795.556 626.667 805.505 626.667 817.778V844.445H875.556V817.778C875.556 805.505 865.606 795.556 853.333 795.556H848.889V768.889C848.889 756.616 838.94 746.667 826.667 746.667V351.111H851.111L880 253.333H702.222V746.667H675.556Z"/>
              </svg>`,
  base: `<svg class="social-brand-icon" viewBox="0 0 111 111" aria-hidden="true" focusable="false">
                <path d="M54.921 110.034C85.359 110.034 110.034 85.402 110.034 55.017C110.034 24.6319 85.359 0 54.921 0C26.0432 0 2.35281 22.1714 0 50.3923H73.8457V59.6416H0C2.35281 87.8625 26.0432 110.034 54.921 110.034Z"/>
              </svg>`
};

function escapeSocial(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function isHttpUrl(value) {
  return /^https:\/\/[^\s]+$/i.test(String(value || '').trim());
}

function applyText(selector, value) {
  const el = document.querySelector(selector);
  if (el && value != null && value !== '') el.textContent = value;
}

function applyI18n() {
  const { t } = window.KolTiginI18n;
  document.querySelectorAll('[data-i18n]').forEach((el) => {
    const key = el.getAttribute('data-i18n');
    if (key) el.textContent = t(key);
  });
  document.querySelectorAll('[data-i18n-aria]').forEach((el) => {
    const key = el.getAttribute('data-i18n-aria');
    if (key) el.setAttribute('aria-label', t(key));
  });
}

const PRODUCTION_ORIGIN = 'https://koltigin.xyz/';

function canonicalUrl(site) {
  const value = site && site.canonicalUrl;
  if (typeof value === 'string' && value.trim()) {
    return value.trim().endsWith('/') ? value.trim() : value.trim() + '/';
  }
  return PRODUCTION_ORIGIN;
}

function absoluteAssetUrl(site, path) {
  const origin = canonicalUrl(site);
  const raw = path || (site && site.ogImage) || './assets/images/common/og-image.png';
  if (/^https?:\/\//i.test(raw)) return raw;
  return origin + String(raw).replace(/^\.\//, '').replace(/^\/+/, '');
}

function setAttr(selector, attr, value) {
  const el = document.querySelector(selector);
  if (el && value != null && value !== '') el.setAttribute(attr, value);
}

function publicPath(path) {
  if (window.KolTiginRouter && typeof window.KolTiginRouter.publicPath === 'function') {
    return window.KolTiginRouter.publicPath(path);
  }
  const raw = String(path || '').trim();
  if (!raw) return raw;
  if (raw.startsWith('/') || /^(https?:)?\/\//i.test(raw)) return raw;
  return `/${raw.replace(/^\.\//, '')}`;
}

function originUrl(site) {
  return canonicalUrl(site).replace(/\/+$/, '');
}

function routeSeo(site, lang) {
  const router = window.KolTiginRouter;
  const writing = router && router.parseWritingPath(window.location.pathname);
  if (writing) {
    // Mode-aware via writingPublicPath (default LOCALIZED = locale-slug SEO/share).
    const stableId = router.writingStableIdFromRoute
      ? (router.writingStableIdFromRoute(writing) || writing.id)
      : writing.id;
    return {
      routeId: 'writing',
      type: 'article',
      title: document.title || 'KolTigin',
      description: document.querySelector('meta[name="description"]')?.getAttribute('content') || '',
      url: `${originUrl(site)}${router.writingPublicPath(writing.lang, writing.kind, stableId)}`,
      image: document.querySelector('meta[property="og:image"]')?.getAttribute('content')
        || absoluteAssetUrl(site, `./assets/images/og/writings/${writing.lang}/${writing.kind}/${stableId}.png`)
    };
  }
  const guide = router && router.parseGuidePath(window.location.pathname);
  if (guide) {
    const loc = guide.lang === 'TR' ? 'tr' : 'en';
    const parser = window.guidesParser;
    const title = (parser && parser.currentTitle) || document.title || 'Guide';
    const stableId = router.guideStableIdFromRoute
      ? (router.guideStableIdFromRoute(guide) || guide.id)
      : guide.id;
    return {
      routeId: 'guide',
      type: 'article',
      title,
      description: document.querySelector('meta[name="description"]')?.getAttribute('content') || '',
      url: `${originUrl(site)}${router.guidePublicPath(stableId, guide.lang)}`,
      image: absoluteAssetUrl(site, `./assets/images/og/guides/${loc}/${stableId}.png`)
    };
  }
  const routeId = router ? router.sectionForPath(window.location.pathname).id : 'home';
  const routes = site && site.seo && site.seo.routes;
  const pageSeo = routes && routes[routeId];
  const localized = pageSeo && (pageSeo[lang] || pageSeo.en);
  const fallback = site && site.seo && (site.seo[lang] || site.seo.en || site.seo);
  const ogImage = (pageSeo && pageSeo.ogImage) || (site && site.ogImage);
  return {
    routeId,
    type: 'website',
    title: (localized && localized.title) || (fallback && fallback.title) || 'KolTigin',
    description: (localized && localized.description) || (fallback && fallback.description) || '',
    url: router ? `${originUrl(site)}${router.sectionForPath(window.location.pathname).path}` : canonicalUrl(site),
    image: absoluteAssetUrl(site, ogImage)
  };
}

function applySeo() {
  const site = window.KolTiginI18n.site;
  const lang = window.KolTiginI18n.language;
  if (!site) return;
  const router = window.KolTiginRouter;
  const map = window.KolTiginUrlMap;
  const detail = router && (router.parseWritingPath(window.location.pathname) || router.parseGuidePath(window.location.pathname));
  if (detail && map && !map.isReady()) return;

  const seo = routeSeo(site, lang);
  const image = seo.image;

  document.title = seo.title;
  setAttr('meta[name="description"]', 'content', seo.description);
  setAttr('link[rel="canonical"]', 'href', seo.url);
  setAttr('meta[property="og:type"]', 'content', seo.type || 'website');
  setAttr('meta[property="og:title"]', 'content', seo.title);
  setAttr('meta[property="og:description"]', 'content', seo.description);
  setAttr('meta[property="og:url"]', 'content', seo.url);
  setAttr('meta[property="og:image"]', 'content', image);
  setAttr('meta[property="og:locale"]', 'content', lang === 'tr' ? 'tr_TR' : 'en_US');
  setAttr('meta[name="twitter:card"]', 'content', 'summary_large_image');
  setAttr('meta[name="twitter:title"]', 'content', seo.title);
  setAttr('meta[name="twitter:description"]', 'content', seo.description);
  setAttr('meta[name="twitter:image"]', 'content', image);
}

window.applyRouteSeo = applySeo;

function applyLangSwitch() {
  const lang = window.KolTiginI18n.language;
  const label = window.KolTiginI18n.t('lang.label', null, 'Language');
  document.querySelectorAll('[data-lang-switch]').forEach((group) => {
    group.setAttribute('aria-label', label);
    group.querySelectorAll('[data-set-lang]').forEach((button) => {
      const code = button.getAttribute('data-set-lang');
      const active = code === lang;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
      const visibleCode = code === 'tr' ? 'TR' : 'EN';
      const nameKey = code === 'tr' ? 'lang.trName' : 'lang.enName';
      const languageName = window.KolTiginI18n.t(nameKey, null, code === 'tr' ? 'Türkçe' : 'English');
      button.setAttribute('aria-label', `${visibleCode} — ${languageName}`);
    });
  });
}

function applySiteConfig() {
  const site = window.KolTiginI18n.site;
  if (!site) return;
  const { localized } = window.KolTiginI18n;

  applySeo();

  const avatar = document.querySelector('.avatar-box img');
  if (avatar && site.avatar) {
    avatar.src = publicPath(site.avatar);
    avatar.alt = site.displayName || avatar.alt;
  }

  const nameEl = document.querySelector('.sidebar .name');
  if (nameEl && site.displayName) {
    nameEl.textContent = site.displayName;
    nameEl.setAttribute('title', site.displayName);
  }

  applyText('.title-motto', site.motto);
  applyText('.title-focus', localized(site.tagline));

  const mailLink = document.querySelector('.contact-item a[href^="mailto:"]');
  if (mailLink && site.email) {
    mailLink.href = `mailto:${site.email}`;
    mailLink.textContent = site.email;
  }

  const wa = site.whatsapp || {};
  const waLink = document.querySelector('.contact-item a[href*="wa.me"]');
  if (waLink) {
    if (wa.url) waLink.href = wa.url;
    if (wa.display) waLink.textContent = wa.display;
  }

  const address = document.querySelector('.contacts-list address');
  if (address) address.textContent = localized(site.location) || address.textContent;

  const socialList = document.querySelector('.social-list');
  if (socialList && Array.isArray(site.social)) {
    socialList.innerHTML = site.social.map((item) => {
      const url = String(item.url || '').trim();
      if (!isHttpUrl(url)) return '';
      const label = escapeSocial(localized(item.label) || item.id || '');
      const brand = SOCIAL_BRAND_SVG[item.icon] || SOCIAL_BRAND_SVG[item.id];
      const icon = brand
        ? brand
        : `<ion-icon name="${escapeSocial(item.icon || 'link-outline')}"></ion-icon>`;
      return `<li class="social-item">
            <a href="${escapeSocial(url)}" class="social-link" target="_blank" rel="noopener noreferrer" aria-label="${label}" title="${label}">
              ${icon}
            </a>
          </li>`;
    }).join('');
  }

  applyLangSwitch();
}

function bindLangSwitch() {
  if (document.body.dataset.langSwitchBound) return;
  document.body.dataset.langSwitchBound = 'true';
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-set-lang]');
    if (!button || !window.KolTiginI18n) return;
    event.preventDefault();
    event.stopPropagation();
    window.KolTiginI18n.setLanguage(button.getAttribute('data-set-lang'));
    const writing = window.KolTiginRouter && window.KolTiginRouter.parseWritingPath(window.location.pathname);
    if (writing) {
      const loc = button.getAttribute('data-set-lang') === 'tr' ? 'tr' : 'en';
      const slugKey = loc === 'tr' ? 'trSlug' : 'enSlug';
      const embeddedSlug = String(document.documentElement.dataset[slugKey] || '').trim();
      const counterpart = window.KolTiginRouter.writingLocalizedCounterpartPath
        ? window.KolTiginRouter.writingLocalizedCounterpartPath(writing, loc)
        : '';
      const stableId = window.KolTiginRouter.writingStableIdFromRoute
        ? window.KolTiginRouter.writingStableIdFromRoute(writing)
        : writing.id;
      const next = embeddedSlug && window.KolTiginRouter.writingLocalizedPublicPath
        ? window.KolTiginRouter.writingLocalizedPublicPath(loc, writing.kind, embeddedSlug)
        : counterpart || window.KolTiginRouter.writingPublicPath(loc, writing.kind, stableId || writing.id);
      if (window.KolTiginRouter.normalizePath(window.location.pathname) !== window.KolTiginRouter.normalizePath(next)) {
        window.location.assign(next);
      }
    }
  });
}

if (window.KolTiginUrlMap && typeof window.KolTiginUrlMap.load === 'function') {
  window.KolTiginUrlMap.load().then(() => applySeo()).catch(() => {});
}

function refreshChrome() {
  applyI18n();
  applySiteConfig();
  if (window.KolTiginLastUpdate && typeof window.KolTiginLastUpdate.setLocale === 'function') {
    window.KolTiginLastUpdate.setLocale(window.KolTiginI18n.language);
  }
}

if (window.KolTiginI18n && window.KolTiginI18n.ready) {
  bindLangSwitch();
  window.KolTiginI18n.ready.then(refreshChrome).catch((error) => {
    console.error('site.js:', error);
  });
  window.KolTiginI18n.onChange(refreshChrome);
}
