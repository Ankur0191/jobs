"""DOM heuristics shared by the learning recorder and replay crawler."""

from __future__ import annotations

from typing import Any

EXTRACTOR_JS = r"""
() => {
  const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 &&
      style.visibility !== 'hidden' && style.display !== 'none';
  };
  const cssPath = (el) => {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
      let part = node.tagName.toLowerCase();
      if (node.getAttribute('data-testid')) {
        part += '[data-testid="' + node.getAttribute('data-testid').replace(/"/g, '\\"') + '"]';
        parts.unshift(part);
        break;
      }
      if (node.parentElement) {
        const peers = Array.from(node.parentElement.children).filter(
          (peer) => peer.tagName === node.tagName
        );
        if (peers.length > 1) part += ':nth-of-type(' + (peers.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  const roleOf = (el) => {
    const explicit = el.getAttribute('role');
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'submit' || type === 'button') return 'button';
      return 'textbox';
    }
    return '';
  };
  const targetInfo = (el) => ({
    tag: el.tagName ? el.tagName.toLowerCase() : '',
    css: cssPath(el),
    role: roleOf(el),
    name: clean(el.getAttribute('aria-label') || el.innerText || el.textContent).slice(0, 180),
    text: clean(el.innerText || el.textContent).slice(0, 180),
    href: el.href || '',
    type: el.getAttribute('type') || '',
    inputName: el.getAttribute('name') || '',
    value: el.value === undefined ? '' : String(el.value).slice(0, 500),
    checked: !!el.checked
  });
  const countFromText = (text) => {
    const match = text.match(/(?:\(([\d,]+)\)\s*jobs?|\b([\d,]+)\s+jobs?\b)/i);
    if (!match) return null;
    return Number((match[1] || match[2]).replace(/,/g, ''));
  };
  const absoluteHref = (href) => {
    try { return new URL(href, location.href).href; } catch (_) { return ''; }
  };
  const cardTextFor = (anchor) => {
    let node = anchor;
    let best = clean(anchor.innerText || anchor.textContent);
    for (let depth = 0; depth < 5 && node && node.parentElement; depth += 1) {
      node = node.parentElement;
      const text = clean(node.innerText || node.textContent);
      if (text.length >= 35 && text.length <= 3500) {
        best = text;
        if (/\b(location|posted|apply|employment|full.?time|part.?time|contract)\b/i.test(text)) break;
      }
    }
    return best.slice(0, 3500);
  };

  const links = [];
  const seenLinks = new Set();
  for (const anchor of Array.from(document.querySelectorAll('a[href]'))) {
    if (!visible(anchor)) continue;
    const text = clean(anchor.innerText || anchor.textContent);
    const href = absoluteHref(anchor.getAttribute('href'));
    if (!href || !text) continue;
    const key = href + '|' + text;
    if (seenLinks.has(key)) continue;
    seenLinks.add(key);
    links.push({
      text: text.slice(0, 180),
      href,
      rel: anchor.getAttribute('rel') || '',
      ariaLabel: anchor.getAttribute('aria-label') || '',
      css: cssPath(anchor)
    });
  }

  const jobs = [];
  const seenJobs = new Set();
  const jobUrlPattern = /\/job\/|\/jobs\/(?:[a-z0-9_-]{5,})(?:[/?#]|$)|jobid=|job_id=|requisition(?:id)?=|positionid=/i;
  for (const anchor of Array.from(document.querySelectorAll('a[href]'))) {
    if (!visible(anchor)) continue;
    const href = absoluteHref(anchor.getAttribute('href'));
    const title = clean(anchor.innerText || anchor.textContent);
    if (!href || !title || title.length < 3 || title.length > 220) continue;
    const cardText = cardTextFor(anchor);
    const isSmartRecruitersJob =
      /^https?:\/\/jobs\.smartrecruiters\.com\/[^/]+\/[^/?#]+/i.test(href);
    const looksLikeJob = jobUrlPattern.test(href) || isSmartRecruitersJob ||
      /\b(view job|apply now|job details)\b/i.test(title);
    if (!looksLikeJob) continue;
    if (/\b(search jobs|job opportunities|all jobs|audit \/ certification)\b/i.test(title) &&
        !jobUrlPattern.test(href) && !isSmartRecruitersJob) continue;
    if (seenJobs.has(href)) continue;
    seenJobs.add(href);

    // SGS's SmartRecruiters result card has stable semantic elements:
    // h4 = title, first p = industry/category, location dl = location.
    const smartCard = isSmartRecruitersJob
      ? anchor.closest('[class*="ResultItemSmartRecruiters_a-result-item-smart-recruiters"]')
      : null;
    const smartTitle = smartCard
      ? clean((smartCard.querySelector('h4[class*="headline"]') ||
               smartCard.querySelector('h4') || {}).innerText || title)
      : title;
    const categoryElement = smartCard ? smartCard.querySelector('p') : null;
    const category = categoryElement
      ? clean(categoryElement.innerText || categoryElement.textContent)
      : '';
    const locationElement = smartCard
      ? smartCard.querySelector('dl[class*="location"] dd')
      : null;
    const location = locationElement
      ? clean(locationElement.innerText || locationElement.textContent)
      : '';
    let employmentType = '';
    if (smartCard) {
      const employmentList = Array.from(smartCard.querySelectorAll('dl'))
        .find((dl) => !String(dl.className || '').toLowerCase().includes('location'));
      const employmentElement = employmentList ? employmentList.querySelector('dd') : null;
      employmentType = employmentElement
        ? clean(employmentElement.innerText || employmentElement.textContent)
        : '';
    }

    const parsedJobUrl = new URL(href);
    const pathParts = parsedJobUrl.pathname.split('/').filter(Boolean);
    const smartRecruitersId = isSmartRecruitersJob ? (pathParts[pathParts.length - 1] || '') : '';
    const idMatch = href.match(/(?:job|req|requisition|position)[/_-]?([a-z0-9-]{4,})/i);
    jobs.push({
      title: smartTitle,
      url: href,
      job_id: (idMatch && idMatch[1]) || smartRecruitersId,
      category,
      location,
      employment_type: employmentType,
      card_text: smartCard
        ? clean(smartCard.innerText || smartCard.textContent).slice(0, 3500)
        : cardText,
      css: cssPath(anchor)
    });
  }

  const categories = [];
  const seenCategories = new Set();
  const categoryElements = Array.from(document.querySelectorAll(
    'a, button, label, [role="button"], [role="checkbox"], [role="option"], li'
  ));
  for (const el of categoryElements) {
    if (!visible(el)) continue;
    const text = clean(el.innerText || el.textContent);
    const count = countFromText(text);
    if (count === null || text.length < 3 || text.length > 240) continue;
    const key = text.toLowerCase();
    if (seenCategories.has(key)) continue;
    seenCategories.add(key);
    categories.push({
      name: text.replace(/\s*\([\d,]+\)\s*jobs?\s*/i, '').trim(),
      label: text,
      count,
      href: el.href ? absoluteHref(el.href) : '',
      css: cssPath(el),
      tag: el.tagName.toLowerCase(),
      role: roleOf(el)
    });
  }

  const pagination = [];
  const seenPagination = new Set();
  for (const anchor of Array.from(document.querySelectorAll('a[href]'))) {
    if (!visible(anchor)) continue;
    const text = clean(anchor.innerText || anchor.textContent);
    const aria = clean(anchor.getAttribute('aria-label'));
    const rel = clean(anchor.getAttribute('rel'));
    const href = absoluteHref(anchor.getAttribute('href'));
    const isNext = /^(next|next page|›|»|→)$/i.test(text) ||
      /next/i.test(aria) || rel.toLowerCase().includes('next');
    const isPage = /^\d{1,4}$/.test(text);
    if ((!isNext && !isPage) || !href) continue;
    if (seenPagination.has(href)) continue;
    seenPagination.add(href);
    pagination.push({text, aria_label: aria, href, is_next: isNext, css: cssPath(anchor)});
  }

  const controls = [];
  for (const el of Array.from(document.querySelectorAll('input, select, textarea'))) {
    if (!visible(el)) continue;
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const label = clean(
      el.getAttribute('aria-label') ||
      (el.labels && Array.from(el.labels).map((item) => item.innerText).join(' ')) ||
      el.getAttribute('placeholder') ||
      el.getAttribute('name')
    );
    const options = el.tagName.toLowerCase() === 'select'
      ? Array.from(el.options).map((option) => ({
          text: clean(option.text), value: option.value, selected: option.selected
        }))
      : [];
    controls.push({
      tag: el.tagName.toLowerCase(),
      type,
      name: el.getAttribute('name') || '',
      label,
      value: type === 'password' ? '' : (el.value || ''),
      checked: !!el.checked,
      css: cssPath(el),
      options
    });
  }

  const bodyText = clean(document.body ? document.body.innerText : '').slice(0, 30000);
  return {
    url: location.href,
    title: document.title || '',
    captured_at: new Date().toISOString(),
    body_text: bodyText,
    links: links.slice(0, 1500),
    jobs: jobs.slice(0, 800),
    categories: categories.slice(0, 100),
    pagination: pagination.slice(0, 100),
    controls: controls.slice(0, 250)
  };
}
"""


def extract_page(page: Any) -> dict:
    """Return a bounded, JSON-serializable view of the current page."""
    try:
        result = page.evaluate(EXTRACTOR_JS)
        return result if isinstance(result, dict) else {}
    except Exception as exc:
        return {
            "url": getattr(page, "url", ""),
            "title": "",
            "body_text": "",
            "jobs": [],
            "categories": [],
            "pagination": [],
            "links": [],
            "controls": [],
            "extract_error": str(exc)[:500],
        }


DETAIL_EXTRACTOR_JS = r"""
() => {
  const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
  const selectors = [
    '[itemprop="description"]',
    '[class*="job-description" i]',
    '[class*="jobDescription" i]',
    '[id*="job-description" i]',
    '[class*="description" i]',
    'main',
    'article'
  ];
  let description = '';
  for (const selector of selectors) {
    const nodes = Array.from(document.querySelectorAll(selector));
    for (const node of nodes) {
      const text = clean(node.innerText || node.textContent);
      if (text.length > description.length && text.length > 250) description = text;
    }
    if (description.length > 500) break;
  }
  const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
    .map((node) => clean(node.innerText || node.textContent))
    .filter(Boolean).slice(0, 40);
  const metadata = {};
  for (const dt of Array.from(document.querySelectorAll('dt'))) {
    const dd = dt.nextElementSibling;
    if (dd && dd.tagName.toLowerCase() === 'dd') {
      metadata[clean(dt.innerText)] = clean(dd.innerText);
    }
  }
  return {
    url: location.href,
    page_title: document.title || '',
    title: clean((document.querySelector('h1') || {}).innerText || ''),
    headings,
    description_text: description.slice(0, 50000),
    metadata,
    body_text: clean(document.body ? document.body.innerText : '').slice(0, 50000),
    captured_at: new Date().toISOString()
  };
}
"""


def extract_job_detail(page: Any) -> dict:
    try:
        result = page.evaluate(DETAIL_EXTRACTOR_JS)
        return result if isinstance(result, dict) else {}
    except Exception as exc:
        return {"url": getattr(page, "url", ""), "extract_error": str(exc)[:500]}
