"""Ultra-compact DOM extraction scripts and diffing helpers for minimal token usage."""

from __future__ import annotations

import collections
import hashlib
import re
from typing import Any

SNAP_JS = r"""
(opts) => {
  const detail = String((opts && opts.detail) || 'summary').toLowerCase();
  const limit = Number((opts && opts.limit) || (detail === 'full' ? 120 : 50));
  const selector = (opts && opts.selector) || null;
  const includeAll = !!(opts && opts.all);
  const includeHrefs = !!(opts && opts.hrefs) || detail === 'full';
  const viewportOnly = detail === 'full' ? false : !!(opts && opts.viewportOnly);
  const only = (opts && opts.only) ? String(opts.only).toLowerCase() : null;
  const matchRaw = (opts && opts.match) ? String(opts.match) : null;
  let matchRe = null;
  if (matchRaw) {
    try { matchRe = new RegExp(matchRaw, 'i'); } catch (_) { matchRe = null; }
  }
  const query = [
    'a[href]',
    'button',
    'input:not([type="hidden"])',
    'textarea',
    'select',
    '[role="button"]',
    '[role="link"]',
    '[role="tab"]',
    '[role="menuitem"]',
    '[role="checkbox"]',
    '[role="radio"]',
    '[role="combobox"]',
    '[role="textbox"]',
    '[role="switch"]',
    '[contenteditable="true"]'
  ].join(',');

  // Zero-vision Flutter Web accessibility activation
  let flutterA11yEnabled = false;
  const flutterPlaceholder = document.querySelector('flt-semantics-placeholder[aria-label="Enable accessibility"], [aria-label="Enable accessibility"]');
  if (flutterPlaceholder && !document.querySelector('flt-semantics')) {
    try { flutterPlaceholder.click(); flutterA11yEnabled = true; } catch (_) {}
  }

  // Opportunistic zero-cost W3C WebMCP probe (navigator.modelContext)
  let webmcp = false;
  let webmcpTools = [];
  try {
    if (typeof navigator !== 'undefined' && navigator.modelContext) {
      webmcp = true;
      if (typeof navigator.modelContext.getTools === 'function') {
        const t = navigator.modelContext.getTools();
        if (Array.isArray(t)) webmcpTools = t.slice(0, 10).map(x => String((x && x.name) || x));
      }
    }
  } catch (_) {}

  // Deep query piercing open Shadow DOM roots and accessible same-origin iframes
  function queryAllDeep(rootNode, sel) {
    const out = [];
    const seenNodes = new Set();
    function walk(node) {
      if (!node || !node.querySelectorAll) return;
      for (const el of node.querySelectorAll(sel)) {
        if (!seenNodes.has(el)) { seenNodes.add(el); out.push(el); }
      }
      for (const host of node.querySelectorAll('*')) {
        if (host.shadowRoot) walk(host.shadowRoot);
        if (host.tagName === 'IFRAME') {
          try {
            if (host.contentDocument) walk(host.contentDocument);
          } catch (_) {}
        }
      }
    }
    walk(rootNode);
    return out;
  }

  const clean = (s, maxLen = 60) => {
    if (!s) return '';
    const t = String(s).replace(/[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/g, '').replace(/\s+/g, ' ').trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + '…' : t;
  };

  // Level 1: Minimal landmark-only progressive disclosure
  if (detail === 'minimal') {
    const lmSel = 'header, nav, main, article, aside, footer, dialog[open], [role="main"], [role="navigation"], [role="dialog"], [role="banner"], [role="contentinfo"]';
    const lmNodes = Array.from(document.querySelectorAll(lmSel));
    const landmarks = [];
    const seenLm = new Set();
    for (const lm of lmNodes) {
      const st = window.getComputedStyle(lm);
      const r = lm.getBoundingClientRect();
      if (st.display === 'none' || st.visibility === 'hidden' || r.width < 10 || r.height < 10) continue;
      const name = (lm.getAttribute('role') || lm.tagName.toLowerCase()) + (lm.getAttribute('aria-label') ? `(${clean(lm.getAttribute('aria-label'), 24)})` : '');
      const key = `${name}:${Math.round(r.top)}`;
      if (seenLm.has(key)) continue;
      seenLm.add(key);
      const links = lm.querySelectorAll('a[href], [role="link"]').length;
      const buttons = lm.querySelectorAll('button, [role="button"], [role="tab"]').length;
      const inputs = lm.querySelectorAll('input:not([type="hidden"]), textarea, select, [role="textbox"]').length;
      if (links || buttons || inputs) {
        landmarks.push({ landmark: name, links, buttons, inputs });
      }
    }
    return {
      url: location.href,
      title: clean(document.title, 80),
      detail: 'minimal',
      landmarks,
      total_found: queryAllDeep(document, query).length,
      shown: landmarks.length,
      items: [],
      ...(flutterA11yEnabled ? { flutter_a11y_enabled: true } : {}),
      ...(webmcp ? { webmcp: true, webmcp_tools: webmcpTools } : {}),
    };
  }

  let root = selector ? document.querySelector(selector) : null;
  let scopedModal = false;
  if (!root && !selector && !includeAll) {
    const modals = Array.from(document.querySelectorAll('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]'));
    for (let i = modals.length - 1; i >= 0; i--) {
      const m = modals[i];
      const st = window.getComputedStyle(m);
      const r = m.getBoundingClientRect();
      if (st.display !== 'none' && st.visibility !== 'hidden' && r.width >= 100 && r.height >= 60 && m.querySelector(query)) {
        root = m;
        scopedModal = true;
        break;
      }
    }
  }
  if (!root) root = selector ? null : document;
  if (!root) return { error: `Selector not found: ${selector}`, items: [] };

  queryAllDeep(document, '[data-st-ref]').forEach(el => el.removeAttribute('data-st-ref'));

  const nodes = queryAllDeep(root, query);
  const items = [];
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;

  function semanticHint(el) {
    const tid = el.getAttribute('data-testid') || el.getAttribute('data-test') || el.id || '';
    if (tid && !/^\d+$/.test(tid)) return clean(tid, 32);
    const cls = typeof el.className === 'string' ? el.className : '';
    const tokens = cls.split(/\s+/).filter(c => c.length >= 4 && !/^(flex|grid|block|inline|hidden|relative|absolute|fixed|w-|h-|p-|px-|py-|m-|mx-|my-|mt-|mb-|ml-|mr-|text-|bg-|border|rounded|shadow|gap-|items-|justify-|col-|row-)/.test(c));
    return tokens.length ? clean(tokens[0], 32) : '';
  }

  function cardMetaFor(el) {
    const card = el.closest('li, article, [role="listitem"], [data-card], .card');
    if (!card || !card.parentElement) return null;
    const sibs = Array.from(card.parentElement.children).filter(c => c.tagName === card.tagName);
    if (sibs.length < 3) return null;
    const p = card.parentElement;
    const pid = p.id || p.getAttribute('role') || p.tagName.toLowerCase();
    const cardText = clean(card.innerText || card.textContent || '', 90);
    return { group: `${pid}:${card.tagName.toLowerCase()}`, meta: cardText };
  }

  let ref = 0;
  let belowViewport = 0;
  for (const el of nodes) {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) {
      continue;
    }
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    // Skip offscreen / sr-only skip-links that waste top slots
    if (rect.bottom <= 0 || rect.right <= 0) continue;
    if (style.clip === 'rect(0px, 0px, 0px, 0px)' || style.clipPath === 'inset(50%)') continue;

    const inView = rect.bottom >= 0 && rect.top <= vh && rect.right >= 0 && rect.left <= vw;
    if (rect.top > vh) belowViewport += 1;
    if (viewportOnly && !inView) continue;
    if (items.length >= limit) continue;

    let tag = el.tagName.toLowerCase();
    const type = el.getAttribute('type') || '';
    const role = el.getAttribute('role') || '';
    const aria = el.getAttribute('aria-label') || el.getAttribute('title') || '';
    const placeholder = el.getAttribute('placeholder') || '';
    const text = clean(el.innerText || el.textContent || aria || el.getAttribute('alt') || '');
    const hint = !text && !aria && !placeholder ? semanticHint(el) : '';
    const label = text || clean(aria) || clean(placeholder) || hint;

    if (!includeAll && tag === 'a' && /^(skip to |jump to |accessibility help)/i.test(label)) continue;

    const isInputLike = tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
    const isInputRole = ['textbox', 'combobox', 'checkbox', 'radio', 'switch'].includes(role);
    const isButtonLike = tag === 'button' || ['button', 'tab', 'menuitem'].includes(role) || (tag === 'input' && ['submit', 'button', 'reset'].includes(type));
    const isLinkLike = tag === 'a' || role === 'link';

    if (only === 'inputs' && !(isInputLike || isInputRole)) continue;
    if (only === 'buttons' && !isButtonLike) continue;
    if (only === 'links' && !isLinkLike) continue;

    if (!label && !isInputLike) continue;

    const hrefRaw = tag === 'a' ? (el.getAttribute('href') || '') : '';
    const valRaw = (tag === 'input' || tag === 'textarea' || tag === 'select') && type !== 'password' ? (el.value || '') : '';
    if (matchRaw) {
      const hay = `${label} ${placeholder} ${valRaw} ${tag} ${role} ${hrefRaw}`;
      const hit = matchRe ? matchRe.test(hay) : hay.toLowerCase().includes(matchRaw.toLowerCase());
      if (!hit) continue;
    }

    // Normalize generic containers with semantic ARIA roles (Norman affordances)
    if ((tag === 'div' || tag === 'span') && role === 'button') tag = 'button';
    else if ((tag === 'div' || tag === 'span') && role === 'link') tag = 'a';
    else if ((tag === 'div' || tag === 'span') && role === 'textbox') tag = 'input';

    ref += 1;
    el.setAttribute('data-st-ref', String(ref));

    const item = { ref, tag };
    if (type && type !== 'text' && !(tag === 'button' && type === 'button')) item.type = type;
    if (role && role !== tag && !['button', 'link', 'textbox', 'listitem', 'generic', 'presentation', 'none'].includes(role)) item.role = role;
    const cleanVal = clean(valRaw, 40);
    if (label && label !== cleanVal) item.label = label;
    if (placeholder && placeholder !== label) item.placeholder = clean(placeholder, 40);
    if (includeHrefs && tag === 'a') {
      if (hrefRaw && !hrefRaw.startsWith('javascript:')) {
        item.href = clean(hrefRaw, 80);
      }
    }
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      if (type === 'checkbox' || type === 'radio') {
        item.checked = !!el.checked;
      } else if (type !== 'password' && el.value) {
        item.value = clean(el.value, 40);
      }
    }
    if (el.disabled) item.disabled = true;
    if (!includeAll) {
      const cm = cardMetaFor(el);
      if (cm) {
        item.card_group = cm.group;
        let extraMeta = cm.meta || '';
        if (label && extraMeta.toLowerCase().startsWith(label.toLowerCase())) {
          extraMeta = extraMeta.slice(label.length).trim();
        }
        if (extraMeta) item.card_meta = clean(extraMeta, 45);
      }
    }
    items.push(item);
  }

  return {
    url: location.href,
    title: clean(document.title, 80),
    detail,
    modal: scopedModal,
    below_viewport: belowViewport,
    total_found: nodes.length,
    shown: items.length,
    items,
    ...(flutterA11yEnabled ? { flutter_a11y_enabled: true } : {}),
    ...(webmcp ? { webmcp: true, webmcp_tools: webmcpTools } : {}),
  };
}
"""

TEXT_JS = r"""
(opts) => {
  const maxChars = (opts && opts.maxChars) || 3500;
  const selector = (opts && opts.selector) || null;
  let root = selector ? document.querySelector(selector) : null;
  if (!root && !selector) {
    root = document.querySelector('main, article, [role="main"]') || document.body;
  }
  if (!root) {
    return { error: `Selector not found: ${selector}`, url: location.href, title: document.title, text: '' };
  }

  const clone = root.cloneNode(true);
  clone.querySelectorAll(
    'script, style, noscript, svg, template, iframe, nav, footer, aside, [role="navigation"], [role="banner"], [role="contentinfo"], [aria-hidden="true"]'
  ).forEach(el => el.remove());

  const raw = (clone.innerText || clone.textContent || '');
  const lines = [];
  let prev = '';
  for (const line of raw.split(/\r?\n/)) {
    const t = line.replace(/\s+/g, ' ').trim();
    if (t && t !== prev) {
      lines.push(t);
      prev = t;
    }
  }

  let text = lines.join('\n');
  const totalChars = text.length;
  const truncated = totalChars > maxChars;
  if (truncated) {
    text = text.slice(0, maxChars) + `\n... [truncated ${maxChars}/${totalChars} chars]`;
  }

  return {
    url: location.href,
    title: (document.title || '').trim().slice(0, 80),
    truncated,
    chars: text.length,
    text,
  };
}
"""

GREP_JS = r"""
(opts) => {
  const pattern = String((opts && opts.pattern) || '');
  const context = Math.max(0, Number((opts && opts.context) || 0));
  const maxMatches = Math.max(1, Number((opts && opts.maxMatches) || 20));
  const selector = (opts && opts.selector) || null;
  let root = selector ? document.querySelector(selector) : null;
  if (!root && !selector) {
    root = document.querySelector('main, article, [role="main"]') || document.body;
  }
  if (!root) {
    return { error: `Selector not found: ${selector}`, url: location.href, title: document.title, lines: [] };
  }

  const clone = root.cloneNode(true);
  clone.querySelectorAll(
    'script, style, noscript, svg, template, iframe, nav, footer, aside, [role="navigation"], [role="banner"], [role="contentinfo"], [aria-hidden="true"]'
  ).forEach(el => el.remove());

  const raw = (clone.innerText || clone.textContent || '');
  const allLines = [];
  let prev = '';
  for (const line of raw.split(/\r?\n/)) {
    const t = line.replace(/\s+/g, ' ').trim();
    if (t && t !== prev) {
      allLines.push(t);
      prev = t;
    }
  }

  let re = null;
  try { re = new RegExp(pattern, 'i'); } catch (_) { re = null; }
  const needle = pattern.toLowerCase();

  const matchIndices = [];
  for (let i = 0; i < allLines.length; i++) {
    const line = allLines[i];
    const hit = re ? re.test(line) : line.toLowerCase().includes(needle);
    if (hit) matchIndices.push(i);
  }

  const chosen = new Set();
  let matchesShown = 0;
  for (const idx of matchIndices) {
    if (matchesShown >= maxMatches) break;
    matchesShown += 1;
    for (let j = Math.max(0, idx - context); j <= Math.min(allLines.length - 1, idx + context); j++) {
      chosen.add(j);
    }
  }

  const sorted = Array.from(chosen).sort((a, b) => a - b);
  const lines = sorted.map(i => {
    const s = allLines[i].length > 180 ? allLines[i].slice(0, 179) + '…' : allLines[i];
    return `L${i + 1}: ${s}`;
  });

  return {
    url: location.href,
    title: (document.title || '').trim().slice(0, 80),
    total_lines: allLines.length,
    total_matches: matchIndices.length,
    matches_shown: matchesShown,
    lines,
  };
}
"""

FORMS_JS = r"""
(opts) => {
  const includeAll = !!(opts && opts.all);
  document.querySelectorAll('[data-st-ref]').forEach(el => el.removeAttribute('data-st-ref'));

  const query = [
    'input:not([type="hidden"])',
    'textarea',
    'select',
    '[contenteditable="true"]',
    '[role="textbox"]',
    '[role="combobox"]',
    '[role="checkbox"]',
    '[role="switch"]'
  ].join(',');

  let root = document;
  let scopedModal = false;
  if (!includeAll) {
    const modals = Array.from(document.querySelectorAll('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]'));
    for (let i = modals.length - 1; i >= 0; i--) {
      const m = modals[i];
      const st = window.getComputedStyle(m);
      const r = m.getBoundingClientRect();
      if (st.display !== 'none' && st.visibility !== 'hidden' && r.width >= 100 && r.height >= 60 && m.querySelector(query)) {
        root = m;
        scopedModal = true;
        break;
      }
    }
  }

  const clean = (s, maxLen = 60) => {
    if (!s) return '';
    const t = String(s).replace(/\s+/g, ' ').trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + '…' : t;
  };

  const nodes = Array.from(root.querySelectorAll(query));
  const fields = [];
  let ref = 0;

  for (const el of nodes) {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;

    ref += 1;
    el.setAttribute('data-st-ref', String(ref));

    const tag = el.tagName.toLowerCase();
    const type = el.getAttribute('type') || '';
    const name = el.getAttribute('name') || el.getAttribute('id') || '';
    const placeholder = el.getAttribute('placeholder') || '';
    let label = el.getAttribute('aria-label') || el.getAttribute('title') || '';
    if (!label && el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = lbl.innerText || lbl.textContent || '';
    }
    if (!label) {
      const parentLbl = el.closest('label');
      if (parentLbl) label = parentLbl.innerText || parentLbl.textContent || '';
    }

    const f = { ref, tag };
    if (type) f.type = type;
    if (name) f.name = clean(name, 40);
    if (label) f.label = clean(label, 50);
    if (placeholder) f.placeholder = clean(placeholder, 40);
    if (el.required || el.getAttribute('aria-required') === 'true') f.required = true;
    if (el.disabled) f.disabled = true;

    if (type === 'checkbox' || type === 'radio' || el.getAttribute('role') === 'checkbox' || el.getAttribute('role') === 'switch') {
      f.checked = !!(el.checked || el.getAttribute('aria-checked') === 'true');
    } else if (type !== 'password') {
      const val = el.isContentEditable ? (el.innerText || '') : (el.value || '');
      if (val) f.value = clean(val, 50);
    }

    if (tag === 'select') {
      f.options = Array.from(el.options).slice(0, 15).map(o => ({
        value: clean(o.value, 30),
        text: clean(o.text, 40),
      }));
    }

    fields.push(f);
  }

  return {
    url: location.href,
    title: clean(document.title, 80),
    shown: fields.length,
    fields,
  };
}
"""

TABLES_JS = r"""
(opts) => {
  const maxTables = Math.max(1, Number((opts && opts.maxTables) || 5));
  const maxRows = Math.max(1, Number((opts && opts.maxRows) || 30));

  const clean = (s, maxLen = 60) => {
    if (!s) return '';
    const t = String(s).replace(/\s+/g, ' ').trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + '…' : t;
  };

  const allTables = Array.from(document.querySelectorAll('table'));
  const tables = [];

  for (const tbl of allTables) {
    if (tables.length >= maxTables) break;
    const style = window.getComputedStyle(tbl);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    const rect = tbl.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;

    const trs = Array.from(tbl.querySelectorAll('tr'));
    const rows = [];
    for (let i = 0; i < Math.min(trs.length, maxRows); i++) {
      const cells = Array.from(trs[i].querySelectorAll('th, td')).map(c => clean(c.innerText || c.textContent || ''));
      if (cells.some(Boolean)) rows.push(cells);
    }
    if (rows.length > 0) {
      tables.push({
        index: tables.length,
        total_rows: trs.length,
        rows,
      });
    }
  }

  return {
    url: location.href,
    title: clean(document.title, 80),
    shown: tables.length,
    tables,
  };
}
"""


SETTLE_JS = r"""
(opts) => new Promise((resolve) => {
  const idleMs = Math.max(50, Number((opts && opts.idleMs) || 150));
  const maxMs = Math.max(idleMs, Number((opts && opts.maxMs) || 3000));
  let done = false;
  let idleTimer = null;
  let maxTimer = null;
  const observer = new MutationObserver(() => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(finish, idleMs);
  });
  function finish() {
    if (done) return;
    done = true;
    observer.disconnect();
    clearTimeout(idleTimer);
    clearTimeout(maxTimer);
    resolve({ ok: true, settled: true });
  }
  const target = document.body || document.documentElement;
  if (target) {
    observer.observe(target, { childList: true, subtree: true });
  }
  idleTimer = setTimeout(finish, idleMs);
  maxTimer = setTimeout(finish, maxMs);
})
"""

DISMISS_COOKIES_JS = r"""
async (opts) => {
  const cachedSelectors = Array.isArray(opts && opts.cachedSelectors) ? opts.cachedSelectors : [];
  const isVisible = (el) => {
    if (!el || !el.isConnected) return false;
    const st = window.getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 4 && r.height >= 4;
  };
  const waitDismissed = async (el) => {
    for (let i = 0; i < 6; i++) {
      if (!isVisible(el)) return true;
      await new Promise((r) => setTimeout(r, 35));
    }
    return !isVisible(el);
  };
  const durableSel = (el) => {
    const tid = el.getAttribute('data-testid') || el.getAttribute('data-test') || '';
    if (tid) return `[data-testid="${tid.replace(/"/g, '\\"')}"]`;
    if (el.id && !/^\d+$/.test(el.id)) return `#${CSS.escape(el.id)}`;
    const aria = el.getAttribute('aria-label') || '';
    if (aria) return `${el.tagName.toLowerCase()}[aria-label="${aria.replace(/"/g, '\\"')}"]`;
    const txt = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
    return txt ? `text=${txt.slice(0, 50)}` : '';
  };

  // 1. Try cached per-domain selector first (strictly verify dismissal)
  for (const sel of cachedSelectors) {
    let el = null;
    try {
      if (sel.startsWith('text=')) {
        const needle = sel.slice(5).toLowerCase();
        el = Array.from(document.querySelectorAll('button, a, [role="button"]')).find(
          c => isVisible(c) && (c.innerText || c.textContent || '').trim().toLowerCase().includes(needle)
        );
      } else {
        el = document.querySelector(sel);
      }
    } catch (_) { el = null; }
    if (el && isVisible(el)) {
      el.click();
      const dismissed = await waitDismissed(el);
      return { ok: true, dismissed, clicked: true, from_cache: true, selector: sel, url: location.href };
    }
  }

  // 2. Scan visible cookie/consent containers for explicit reject/accept buttons
  const containerSel = [
    '[id*="cookie" i]', '[class*="cookie" i]', '[id*="consent" i]', '[class*="consent" i]',
    '[id*="gdpr" i]', '[class*="gdpr" i]', '[id*="onetrust" i]', '[aria-label*="cookie" i]',
    '[aria-label*="consent" i]', 'dialog[open]', '[role="dialog"]', '[role="alertdialog"]'
  ].join(',');
  const cookieHintRe = /(cookie|consent|gdpr|privacy|tracking|we use cookies)/i;
  const rejectRe = /^(reject all|decline all|decline|reject|refuse all|only necessary|necessary only|essential only)$/i;
  const acceptRe = /^(accept all|accept cookies|accept|allow all|i agree|agree|got it|ok|continue)$/i;

  const containers = Array.from(document.querySelectorAll(containerSel)).filter(c => {
    if (!isVisible(c)) return false;
    const txt = (c.innerText || c.textContent || '').slice(0, 1200);
    return cookieHintRe.test(txt) || cookieHintRe.test(c.id || '') || cookieHintRe.test(String(c.className || ''));
  });

  let bestBtn = null;
  let bestScore = 0;
  for (const box of containers) {
    for (const btn of box.querySelectorAll('button, a[role="button"], [role="button"], input[type="button"], input[type="submit"]')) {
      if (!isVisible(btn)) continue;
      const label = (btn.innerText || btn.textContent || btn.getAttribute('aria-label') || btn.value || '').replace(/\s+/g, ' ').trim();
      if (!label || label.length > 40) continue;
      let score = 0;
      if (rejectRe.test(label)) score = 10;
      else if (acceptRe.test(label)) score = 8;
      if (score > bestScore) {
        bestScore = score;
        bestBtn = btn;
      }
    }
  }
  if (!bestBtn) {
    return { ok: true, dismissed: false, url: location.href };
  }
  const sel = durableSel(bestBtn);
  const label = (bestBtn.innerText || bestBtn.textContent || bestBtn.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
  bestBtn.click();
  const dismissed = await waitDismissed(bestBtn);
  return {
    ok: true,
    dismissed,
    clicked: true,
    label,
    selector: sel,
    url: location.href,
  };
}
"""


def _collapse_key(item: dict[str, Any]) -> tuple[str, int] | None:
    """Return (group_key, min_threshold) or None.

    Information-theoretic safety rule:
    - Exact identical labels (e.g. 'Add to cart' x5) collapse at threshold=3.
    - 4+ word prefix matches (e.g. 'Open control menu for post by ...') collapse at threshold=4.
    - Distinct 2-3 word choices (e.g. 'Sign in with Google / GitHub / Apple') are NEVER collapsed!
    """
    tag = str(item.get("tag") or "")
    if tag in ("input", "textarea", "select"):
        return None
    label = str(item.get("label") or "").strip().lower()
    if not label:
        return None
    words = label.split()
    if len(words) >= 5:
        return (f"prefix:{tag}|{' '.join(words[:4])}", 4)
    return (f"exact:{tag}|{label}", 3)


def collapse_repeated_items(items: list[dict[str, Any]], threshold: int = 3) -> list[dict[str, Any]]:
    """Collapse repeated sibling action patterns without hiding distinct choices."""
    groups: dict[str, list[dict[str, Any]]] = {}
    thresholds: dict[str, int] = {}
    for it in items:
        res = _collapse_key(it)
        if res:
            key, min_t = res
            groups.setdefault(key, []).append(it)
            thresholds[key] = max(threshold, min_t)

    collapsed_keys = {k for k, v in groups.items() if len(v) >= thresholds[k]}
    if not collapsed_keys:
        return items

    emitted: set[str] = set()
    out: list[dict[str, Any]] = []
    for it in items:
        res = _collapse_key(it)
        key = res[0] if res else None
        if key and key in collapsed_keys:
            if key in emitted:
                continue
            emitted.add(key)
            grp = groups[key]
            rep = dict(grp[0])
            rep["repeat_count"] = len(grp)
            rep["repeat_refs"] = [g["ref"] for g in grp[1:8]]
            out.append(rep)
        else:
            out.append(it)
    return out


def _item_sig(item: dict[str, Any]) -> tuple[Any, ...]:
    return (
        item.get("tag"),
        item.get("type"),
        item.get("role"),
        item.get("label"),
        item.get("placeholder"),
        item.get("value"),
        item.get("checked"),
        item.get("disabled"),
    )


def compute_snap_diff(prev: dict[str, Any] | None, curr: dict[str, Any]) -> dict[str, Any]:
    """Return only added/changed items compared to the previous snap on the same URL."""
    if not prev or prev.get("url") != curr.get("url"):
        return {**curr, "diff": False}

    prev_sigs = {_item_sig(it) for it in prev.get("items", [])}
    changed = [it for it in curr.get("items", []) if _item_sig(it) not in prev_sigs]
    unchanged = len(curr.get("items", [])) - len(changed)
    out = {
        "ok": curr.get("ok", True),
        "diff": True,
        "url": curr.get("url", ""),
        "title": curr.get("title", ""),
        "total_found": curr.get("total_found", 0),
        "shown": len(changed),
        "unchanged": unchanged,
        "items": changed,
    }
    if curr.get("seq") is not None:
        out["seq"] = curr["seq"]
    if prev.get("seq") is not None:
        out["base_seq"] = prev["seq"]
    if curr.get("below_viewport"):
        out["below_viewport"] = curr["below_viewport"]
    if curr.get("loop_warning"):
        out["loop_warning"] = curr["loop_warning"]
    return out


# ---------------------------------------------------------------------------
# RoadRunner / DEPTA Repeating-Card Folding -> Read-Only TOON Tables
# ---------------------------------------------------------------------------

def _toon_escape(val: Any) -> str:
    s = str(val or "").replace("\r", " ").replace("\n", " ").strip()
    if "," in s or '"' in s:
        return '"' + s.replace('"', '""') + '"'
    return s


def fold_repeating_cards_toon(
    items: list[dict[str, Any]],
    min_rows: int = 3,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fold >=min_rows isomorphic sibling card items into compact read-only TOON tables."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        grp = it.get("card_group")
        if grp and it.get("label"):
            groups.setdefault(f"{grp}|{it.get('tag', '')}", []).append(it)

    foldable = {k: v for k, v in groups.items() if len(v) >= min_rows}
    if not foldable:
        cleaned = [{k: v for k, v in it.items() if k not in ("card_group", "card_meta")} for it in items]
        return cleaned, []

    folded_refs: set[int] = set()
    toon_blocks: list[str] = []
    for key, rows in foldable.items():
        has_meta = any(r.get("card_meta") for r in rows)
        has_href = any(r.get("href") for r in rows)
        cols = ["ref", "label"]
        if has_meta:
            cols.append("meta")
        if has_href:
            cols.append("href")
        name = re.sub(r"[^a-zA-Z0-9_]", "_", key.split("|", 1)[0]).strip("_") or "cards"
        lines = [f"{name}[{len(rows)}]{{{','.join(cols)}}}:"]
        for r in rows:
            vals = [str(r["ref"]), _toon_escape(r.get("label", ""))]
            if has_meta:
                vals.append(_toon_escape(r.get("card_meta", "")))
            if has_href:
                vals.append(_toon_escape(r.get("href", "")))
            lines.append(",".join(vals))
        block = "\n".join(lines)
        # Only fold if TOON is genuinely compact (never inflate token count)
        raw_est = sum(len(f'[{r["ref"]}] {r.get("tag","")} "{r.get("label","")}"') + 1 for r in rows)
        if not has_meta and len(block) > raw_est:
            continue
        for r in rows:
            folded_refs.add(int(r["ref"]))
        toon_blocks.append(block)

    remaining = [
        {k: v for k, v in it.items() if k not in ("card_group", "card_meta")}
        for it in items
        if int(it.get("ref", -1)) not in folded_refs
    ]
    return remaining, toon_blocks


# ---------------------------------------------------------------------------
# 64-Bit SimHash + Quake-III 32-Slot Ring Buffer & Loop Detector
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[a-z0-9_]+")


def simhash64(text: str) -> int:
    """Compute a 64-bit locality-sensitive SimHash over normalized tokens."""
    tokens = _WORD_RE.findall((text or "").lower())
    if not tokens:
        return 0
    weights = [0] * 64
    for tok in tokens:
        h = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "big")
        for bit in range(64):
            if (h >> bit) & 1:
                weights[bit] += 1
            else:
                weights[bit] -= 1
    out = 0
    for bit in range(64):
        if weights[bit] > 0:
            out |= 1 << bit
    return out


def hamming_distance64(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def snap_fingerprint(snap: dict[str, Any]) -> int:
    parts = [str(snap.get("url") or ""), str(snap.get("title") or "")]
    for it in snap.get("items") or []:
        parts.append(f"{it.get('tag','')}:{it.get('label','')}:{it.get('value','')}:{it.get('checked','')}")
    for tb in snap.get("toon_blocks") or []:
        parts.append(tb)
    return simhash64(" ".join(parts))


class SnapRingBuffer:
    """Quake-III style 32-slot acknowledged snapshot ring buffer + SimHash loop breaker."""

    def __init__(self, maxlen: int = 32) -> None:
        self._maxlen = maxlen
        self._seq: dict[str, int] = {}
        self._ring: dict[str, collections.deque[tuple[int, dict[str, Any], int]]] = {}
        self._action_hashes: dict[str, collections.deque[int]] = {}

    def record(self, tab_key: str, snap: dict[str, Any], *, is_action: bool = False) -> tuple[int, str | None]:
        seq = self._seq.get(tab_key, 0) + 1
        self._seq[tab_key] = seq
        snap["seq"] = seq
        fp = snap_fingerprint(snap)
        snap["simhash"] = f"{fp:016x}"

        ring = self._ring.setdefault(tab_key, collections.deque(maxlen=self._maxlen))
        ring.append((seq, snap, fp))

        warning: str | None = None
        if is_action:
            hist = self._action_hashes.setdefault(tab_key, collections.deque(maxlen=4))
            if len(hist) >= 2 and hamming_distance64(fp, hist[-1]) <= 3 and hamming_distance64(fp, hist[-2]) <= 3:
                warning = (
                    "[LOOP WARNING: Page state unchanged (SimHash Hamming<=3) across last 2 actions; "
                    "try a different selector, scroll, or snap --all]"
                )
                snap["loop_warning"] = warning
            hist.append(fp)
        return seq, warning

    def get_by_seq(self, tab_key: str, seq: int) -> dict[str, Any] | None:
        for s, snap, _ in self._ring.get(tab_key, ()):
            if s == seq:
                return snap
        return None

    def get_previous(self, tab_key: str) -> dict[str, Any] | None:
        ring = self._ring.get(tab_key)
        if not ring or len(ring) < 2:
            return None
        return ring[-2][1]

    def diff_from(self, tab_key: str, curr: dict[str, Any], *, since_seq: int | None = None) -> dict[str, Any]:
        if since_seq is not None:
            base = self.get_by_seq(tab_key, since_seq)
            return compute_snap_diff(base, curr)
        return compute_snap_diff(self.get_previous(tab_key), curr)
