"""Ultra-compact DOM extraction scripts and diffing helpers for minimal token usage."""

from __future__ import annotations

import collections
import csv
import hashlib
import io
import json
import re
import sqlite3
import urllib.parse
from pathlib import Path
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
    '[contenteditable="true"]',
    '[onclick]',
    'div[tabindex]:not([tabindex="-1"])',
    'span[tabindex]:not([tabindex="-1"])'
  ].join(',');

  // Zero-vision Flutter Web accessibility activation
  let flutterA11yEnabled = false;
  const flutterPlaceholder = document.querySelector('flt-semantics-placeholder[aria-label="Enable accessibility"], flt-glass-pane [aria-label="Enable accessibility"], [aria-label="Enable accessibility"]');
  if (flutterPlaceholder && !document.querySelector('flt-semantics')) {
    try { flutterPlaceholder.click(); flutterA11yEnabled = true; } catch (_) {}
  }

  // Zero-vision Google Docs canvas SVG aria-label recovery
  let docsCanvasLines = [];
  try {
    if (location.hostname === 'docs.google.com' || document.querySelector('.kix-rotatingtilemanager-content')) {
      const svgs = document.querySelectorAll('.kix-rotatingtilemanager-content svg [aria-label]');
      for (const s of svgs) {
        const lbl = (s.getAttribute('aria-label') || '').trim();
        if (lbl && docsCanvasLines.length < 40) docsCanvasLines.push(lbl);
      }
    }
  } catch (_) {}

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

  // Deep query piercing open Shadow DOM roots, same-origin iframes, and differential clickable div/span widgets
  function hasReactClick(el) {
    try {
      for (const k of Object.keys(el)) {
        if ((k.startsWith('__reactProps$') || k.startsWith('__reactFiber$')) && el[k]) {
          const obj = k.startsWith('__reactFiber$') ? (el[k].memoizedProps || {}) : el[k];
          if (typeof obj.onClick === 'function' || typeof obj.onMouseDown === 'function') return true;
        }
      }
    } catch (_) {}
    return false;
  }

  function queryAllDeep(rootNode, sel, includeCustomClickables = false) {
    const out = [];
    const seenNodes = new Set();
    function walk(node) {
      if (!node || !node.querySelectorAll) return;
      for (const el of node.querySelectorAll(sel)) {
        if (!seenNodes.has(el)) { seenNodes.add(el); out.push(el); }
      }
      for (const host of node.querySelectorAll('*')) {
        if (includeCustomClickables && !seenNodes.has(host) && (host.tagName === 'DIV' || host.tagName === 'SPAN')) {
          // Differential cursor:pointer or React fiber onClick, pruning skin spans inside atomic controls
          if (!host.closest('a[href], button, [role="button"], [role="link"]')) {
            const st = window.getComputedStyle(host);
            const pSt = host.parentElement ? window.getComputedStyle(host.parentElement) : null;
            const diffPointer = st.cursor === 'pointer' && (!pSt || pSt.cursor !== 'pointer');
            if ((diffPointer || hasReactClick(host)) && host.childElementCount <= 4) {
              seenNodes.add(host);
              out.push(host);
            }
          }
        }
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

  // F6-F8 multi-point shadow-piercing geometric occlusion check
  function isOccluded(el, rect) {
    try {
      const rootNode = el.getRootNode ? el.getRootNode() : document;
      const doc = el.ownerDocument || document;
      if (doc !== document) return false; // iframe coords are frame-local
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 800;
      const pts = [
        [rect.left + rect.width * 0.5, rect.top + rect.height * 0.5],
        [rect.left + Math.min(4, rect.width * 0.2), rect.top + Math.min(4, rect.height * 0.2)],
        [rect.right - Math.min(4, rect.width * 0.2), rect.bottom - Math.min(4, rect.height * 0.2)],
      ];
      let tested = 0;
      for (const [px, py] of pts) {
        if (px < 0 || py < 0 || px > vw || py > vh) continue;
        tested++;
        const hitStack = (rootNode && typeof rootNode.elementsFromPoint === 'function')
          ? rootNode.elementsFromPoint(px, py)
          : (document.elementsFromPoint ? document.elementsFromPoint(px, py) : []);
        if (!hitStack || !hitStack.length) return false;
        let top = hitStack[0];
        // Pierce shadow host if ray hits host
        let guard = 0;
        while (top && top !== el && top.shadowRoot && typeof top.shadowRoot.elementsFromPoint === 'function' && guard++ < 4) {
          const inner = top.shadowRoot.elementsFromPoint(px, py);
          if (!inner || !inner.length || inner[0] === top) break;
          top = inner[0];
        }
        if (top === el || el.contains(top) || (top && top.contains && top.contains(el) && top.tagName !== 'DIALOG')) {
          return false; // At least one point is unobstructed
        }
      }
      return tested > 0;
    } catch (_) {
      return false;
    }
  }

  const clean = (s, maxLen = 60) => {
    if (!s) return '';
    const t = String(s).replace(/[\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ue000-\uf8ff]/g, '').replace(/\s+/g, ' ').trim();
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

  const nodes = queryAllDeep(root, query, true);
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
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) < 0.05) {
      continue;
    }
    if (el.getAttribute('aria-hidden') === 'true' || el.closest('[inert]')) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    // Skip offscreen / sr-only skip-links that waste top slots
    if (rect.bottom <= 0 || rect.right <= 0) continue;
    if (style.clip === 'rect(0px, 0px, 0px, 0px)' || style.clipPath === 'inset(50%)') continue;

    const inView = rect.bottom >= 0 && rect.top <= vh && rect.right >= 0 && rect.left <= vw;
    if (rect.top > vh) belowViewport += 1;
    if (viewportOnly && !inView) continue;
    // F6-F8 geometric occlusion filter (skip controls buried under modals/overlays)
    if (!includeAll && inView && isOccluded(el, rect)) continue;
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
    ...(window.__stHasClosedShadow ? { _has_closed_shadow: true } : {}),
    ...(flutterA11yEnabled ? { flutter_a11y_enabled: true } : {}),
    ...(docsCanvasLines.length ? { docs_canvas_lines: docsCanvasLines } : {}),
    ...(webmcp ? { webmcp: true, webmcp_tools: webmcpTools } : {}),
  };
}
"""

CANVAS_HOOK_JS = r"""
(() => {
  if (window.__stCanvasHooked) return;
  window.__stCanvasHooked = true;
  window.__stCanvasText = [];
  const proto = typeof CanvasRenderingContext2D !== 'undefined' ? CanvasRenderingContext2D.prototype : null;
  if (!proto) return;
  for (const fnName of ['fillText', 'strokeText']) {
    const orig = proto[fnName];
    if (typeof orig !== 'function') continue;
    proto[fnName] = function(text, x, y, maxWidth) {
      try {
        const s = String(text || '').trim();
        if (s && window.__stCanvasText.length < 200) {
          const m = typeof this.getTransform === 'function' ? this.getTransform() : { e: 0, f: 0 };
          window.__stCanvasText.push({
            text: s.slice(0, 80),
            x: Math.round((Number(x) || 0) + (m.e || 0)),
            y: Math.round((Number(y) || 0) + (m.f || 0)),
          });
        }
      } catch (_) {}
      return orig.apply(this, arguments);
    };
  }
})();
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
  const idleMs = Math.max(40, Number((opts && opts.idleMs) || 80));
  const maxMs = Math.max(idleMs, Number((opts && opts.maxMs) || 2500));
  const targetSel = (opts && opts.target) || null;
  let done = false;
  let idleTimer = null;
  let maxTimer = null;
  let rafCount = 0;

  const observer = new MutationObserver(() => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(checkStability, idleMs);
  });

  function finish(mode) {
    if (done) return;
    done = true;
    observer.disconnect();
    clearTimeout(idleTimer);
    clearTimeout(maxTimer);
    resolve({ ok: true, settled: true, mode: mode || 'quiescent', visible: document.visibilityState === 'visible' });
  }

  function checkStability() {
    if (done) return;
    // Visibility-aware 2-rAF check: skip rAF in background/occluded tabs where Chrome throttles rAF
    if (document.visibilityState !== 'visible' || typeof requestAnimationFrame !== 'function') {
      finish('bg-quiescent');
      return;
    }
    const el = targetSel ? document.querySelector(targetSel) : null;
    const r1 = el ? el.getBoundingClientRect() : null;
    requestAnimationFrame(() => {
      if (done) return;
      rafCount++;
      const r2 = el ? el.getBoundingClientRect() : null;
      requestAnimationFrame(() => {
        if (done) return;
        rafCount++;
        if (r1 && r2) {
          const r3 = el.getBoundingClientRect();
          const stable = Math.abs(r2.left - r3.left) < 0.5 && Math.abs(r2.top - r3.top) < 0.5
            && Math.abs(r2.width - r3.width) < 0.5 && Math.abs(r2.height - r3.height) < 0.5;
          if (!stable && rafCount < 8) {
            idleTimer = setTimeout(checkStability, 34);
            return;
          }
        }
        finish('2raf-quiescent');
      });
    });
  }

  const target = document.body || document.documentElement;
  if (target) {
    observer.observe(target, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'hidden', 'style', 'class', 'aria-busy'] });
  }
  idleTimer = setTimeout(checkStability, idleMs);
  maxTimer = setTimeout(() => finish('timeout'), maxMs);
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


def strip_pua(text: str) -> str:
    """Strip Private Use Area icon-font glyphs (U+E000-U+F8FF, U+F0000-U+10FFFF)."""
    if not text:
        return ""
    return re.sub(r"[\ue000-\uf8ff\U000f0000-\U0010ffff]", "", text)


def estimate_tokens(text: str) -> int:
    """Script-aware UTF-8 BPE token estimator (strips PUA glyphs, corrects CJK/RTL/JSON vs chars/4)."""
    if not text:
        return 0
    text = strip_pua(text)
    if not text:
        return 0
    latin = 0
    punct_json = 0
    cjk_rtl = 0
    high_cp = 0
    for ch in text:
        cp = ord(ch)
        if cp < 128:
            if ch in '{}[]:,"\'\\/=<>&|':
                punct_json += 1
            else:
                latin += 1
        elif (
            0x2E80 <= cp <= 0x9FFF  # CJK Unified + Radicals
            or 0xAC00 <= cp <= 0xD7AF  # Hangul
            or 0x3040 <= cp <= 0x30FF  # Hiragana/Katakana
            or 0x0600 <= cp <= 0x06FF  # Arabic
            or 0x0590 <= cp <= 0x05FF  # Hebrew
        ):
            cjk_rtl += 1
        elif cp >= 0xE000:
            high_cp += 1
        else:
            latin += 1
    est = (latin / 4.6) + (punct_json / 2.8) + (cjk_rtl / 1.35) + (high_cp * 2.0)
    return max(1, int(round(est)))


_TOON_HDR_RE = re.compile(r"^([a-zA-Z0-9_]+)\[(\d+)\]\{([^}]+)\}:$")


def _parse_toon_block(block: str) -> tuple[str, list[str], list[dict[str, str]]] | None:
    lines = [ln for ln in (block or "").splitlines() if ln.strip()]
    if not lines:
        return None
    m = _TOON_HDR_RE.match(lines[0].strip())
    if not m:
        return None
    name = m.group(1)
    cols = [c.strip() for c in m.group(3).split(",") if c.strip()]
    rows: list[dict[str, str]] = []
    reader = csv.reader(io.StringIO("\n".join(lines[1:])))
    for raw_row in reader:
        if not raw_row:
            continue
        row = {cols[i]: (raw_row[i] if i < len(raw_row) else "") for i in range(len(cols))}
        rows.append(row)
    return name, cols, rows


def _canonical_entity_key(row: dict[str, str]) -> str:
    href = (row.get("href") or "").strip()
    if href:
        try:
            p = urllib.parse.urlparse(href)
            qs = urllib.parse.parse_qsl(p.query, keep_blank_values=False)
            clean_qs = [(k, v) for k, v in qs if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref"))]
            norm = urllib.parse.urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), "", urllib.parse.urlencode(clean_qs), ""))
            if norm:
                return f"href:{norm.lower()}"
        except Exception:
            pass
    return f"lbl:{(row.get('label') or '').strip().lower()}"


def _collapse_ref_list(refs: list[str]) -> str:
    if len(refs) <= 6:
        return ", ".join(refs)
    return ", ".join(refs[:5]) + f", ... (+{len(refs) - 5} more)"


def diff_toon_blocks(prev_blocks: list[str], curr_blocks: list[str]) -> list[str]:
    """Key-anchored Patience + CopyRect SHIFT TOON structural diff with -removed and 85% MDL fallback."""
    prev_map: dict[str, tuple[str, list[str], list[dict[str, str]]]] = {}
    for b in prev_blocks or []:
        parsed = _parse_toon_block(b)
        if parsed:
            prev_map[parsed[0]] = parsed

    out_diffs: list[str] = []
    seen_names: set[str] = set()

    for block in curr_blocks or []:
        parsed = _parse_toon_block(block)
        if not parsed:
            out_diffs.append(block)
            continue
        name, cols, curr_rows = parsed
        seen_names.add(name)
        if name not in prev_map:
            out_diffs.append(block)
            continue
        _, _, prev_rows = prev_map[name]

        prev_by_key = {_canonical_entity_key(r): (idx, r) for idx, r in enumerate(prev_rows)}
        curr_by_key = {_canonical_entity_key(r): (idx, r) for idx, r in enumerate(curr_rows)}

        shifts: list[int] = []
        changed_patches: list[str] = []
        added_rows: list[dict[str, str]] = []
        unchanged = 0

        for c_idx, crow in enumerate(curr_rows):
            k = _canonical_entity_key(crow)
            if k not in prev_by_key:
                added_rows.append(crow)
                continue
            p_idx, prow = prev_by_key[k]
            shifts.append(c_idx - p_idx)
            diffs_for_row: list[str] = []
            for col in cols:
                if col == "ref":
                    continue
                if crow.get(col, "") != prow.get(col, ""):
                    diffs_for_row.append(f"{col}={_toon_escape(crow.get(col, ''))}")
            if diffs_for_row:
                changed_patches.append(f"~@{crow.get('ref', '?')}: {', '.join(diffs_for_row)}")
            else:
                unchanged += 1

        removed_refs: list[str] = []
        for k, (_, prow) in prev_by_key.items():
            if k not in curr_by_key:
                rref = prow.get("ref", "?")
                rlbl = prow.get("label", "")
                removed_refs.append(f"@{rref}" + (f' "{rlbl[:24]}"' if rlbl else ""))

        # Nothing changed at all in this TOON table -> omit completely!
        if not added_rows and not changed_patches and not removed_refs:
            continue

        # Compute dominant CopyRect index shift
        shift_str = ""
        if shifts:
            mode_shift, mode_cnt = collections.Counter(shifts).most_common(1)[0]
            if mode_shift != 0 and mode_cnt >= 2:
                sign = "+" if mode_shift > 0 else ""
                shift_str = f" SHIFT {sign}{mode_shift} ({mode_cnt} rows)"

        lines = [f"TOON_DIFF {name} (total={len(curr_rows)}, unchanged={unchanged}){shift_str}"]
        if removed_refs:
            lines.append(f"-removed: {_collapse_ref_list(removed_refs)}")
        lines.extend(changed_patches)
        if added_rows:
            lines.append(f"+{name}[{len(added_rows)}]{{{','.join(cols)}}}:")
            for ar in added_rows:
                lines.append(",".join(_toon_escape(ar.get(c, "")) for c in cols))
        diff_text = "\n".join(lines)

        # 85% MDL auto-fallback: if pagination replaced the table, emit clean full TOON block
        if len(diff_text) >= int(0.85 * len(block)):
            out_diffs.append(block)
        else:
            out_diffs.append(diff_text)

    # Report entirely removed TOON groups
    for pname, (_, _, prows) in prev_map.items():
        if pname not in seen_names:
            out_diffs.append(f"TOON_DIFF {pname} (total=0, unchanged=0)\n-removed: all {len(prows)} rows")

    return out_diffs


def compute_snap_diff(prev: dict[str, Any] | None, curr: dict[str, Any]) -> dict[str, Any]:
    """Return added/changed items, explicit -removed items, and key-anchored TOON diffs."""
    if not prev or prev.get("url") != curr.get("url"):
        return {**curr, "diff": False}

    prev_items = prev.get("items", [])
    curr_items = curr.get("items", [])
    prev_sigs = {_item_sig(it) for it in prev_items}
    curr_sigs = {_item_sig(it) for it in curr_items}

    changed = [it for it in curr_items if _item_sig(it) not in prev_sigs]
    removed = [
        {"ref": it.get("ref"), "tag": it.get("tag"), "label": it.get("label", "")}
        for it in prev_items
        if _item_sig(it) not in curr_sigs
    ]
    unchanged = len(curr_items) - len(changed)
    toon_diffs = diff_toon_blocks(prev.get("toon_blocks") or [], curr.get("toon_blocks") or [])

    out: dict[str, Any] = {
        "ok": curr.get("ok", True),
        "diff": True,
        "url": curr.get("url", ""),
        "title": curr.get("title", ""),
        "total_found": curr.get("total_found", 0),
        "shown": len(changed),
        "unchanged": unchanged,
        "items": changed,
    }
    if removed:
        out["removed"] = removed
    if toon_diffs:
        out["toon_diffs"] = toon_diffs
    if curr.get("seq") is not None:
        out["seq"] = curr["seq"]
    if curr.get("snap_id"):
        out["snap_id"] = curr["snap_id"]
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
    """Quake-III style 32-slot acknowledged snapshot ring buffer + SimHash loop breaker + optional SQLite WAL."""

    def __init__(self, maxlen: int = 32, db_path: Path | None = None) -> None:
        self._maxlen = maxlen
        self._db_path = Path(db_path) if db_path else None
        self._seq: dict[str, int] = {}
        self._ring: dict[str, collections.deque[tuple[int, dict[str, Any], int]]] = {}
        self._action_hashes: dict[str, collections.deque[int]] = {}
        if self._db_path is not None:
            self._init_wal()

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_wal(self) -> None:
        conn: sqlite3.Connection | None = None
        try:
            conn = self._connect()
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS snap_ring (
                        tab_key TEXT NOT NULL,
                        seq INTEGER NOT NULL,
                        simhash TEXT NOT NULL,
                        snap_json TEXT NOT NULL,
                        PRIMARY KEY (tab_key, seq)
                    )
                    """
                )
                rows = conn.execute(
                    "SELECT tab_key, seq, simhash, snap_json FROM snap_ring ORDER BY tab_key, seq ASC"
                ).fetchall()
                for tab_key, seq, sh_hex, snap_json in rows:
                    try:
                        snap = json.loads(snap_json)
                        fp = int(sh_hex, 16)
                        ring = self._ring.setdefault(tab_key, collections.deque(maxlen=self._maxlen))
                        ring.append((int(seq), snap, fp))
                        self._seq[tab_key] = max(self._seq.get(tab_key, 0), int(seq))
                    except Exception:
                        continue
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _persist_slot(self, tab_key: str, seq: int, snap: dict[str, Any], fp: int) -> None:
        if self._db_path is None:
            return
        conn: sqlite3.Connection | None = None
        try:
            conn = self._connect()
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO snap_ring (tab_key, seq, simhash, snap_json) VALUES (?, ?, ?, ?)",
                    (tab_key, seq, f"{fp:016x}", json.dumps(snap, ensure_ascii=False, separators=(",", ":"))),
                )
                min_keep = max(0, seq - self._maxlen)
                conn.execute("DELETE FROM snap_ring WHERE tab_key = ? AND seq <= ?", (tab_key, min_keep))
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def record(self, tab_key: str, snap: dict[str, Any], *, is_action: bool = False) -> tuple[int, str | None]:
        seq = self._seq.get(tab_key, 0) + 1
        self._seq[tab_key] = seq
        snap["seq"] = seq
        fp = snap_fingerprint(snap)
        snap["simhash"] = f"{fp:016x}"
        sid_src = f"{snap.get('url', '')}|{snap.get('title', '')}|{fp:016x}|{seq}".encode("utf-8")
        snap["snap_id"] = "s" + hashlib.blake2b(sid_src, digest_size=4).hexdigest()

        ring = self._ring.setdefault(tab_key, collections.deque(maxlen=self._maxlen))
        ring.append((seq, snap, fp))
        self._persist_slot(tab_key, seq, snap, fp)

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

    def get_latest(self, tab_key: str) -> dict[str, Any] | None:
        ring = self._ring.get(tab_key)
        if not ring:
            return None
        return ring[-1][1]

    def get_latest_snap_id(self, tab_key: str) -> str | None:
        latest = self.get_latest(tab_key)
        return str(latest["snap_id"]) if latest and latest.get("snap_id") else None

    def get_latest_url(self, tab_key: str) -> str:
        latest = self.get_latest(tab_key)
        return str(latest.get("url") or "") if latest else ""

    def diff_from(self, tab_key: str, curr: dict[str, Any], *, since_seq: int | None = None) -> dict[str, Any]:
        if since_seq is not None:
            base = self.get_by_seq(tab_key, since_seq)
            return compute_snap_diff(base, curr)
        return compute_snap_diff(self.get_previous(tab_key), curr)


# ---------------------------------------------------------------------------
# Wave 1: IBM 3270 Block-Mode Form Engine (Chromium 3-stage + orthogonal secret denylist)
# ---------------------------------------------------------------------------
FORM_FILL_JS = r"""
(opts) => {
  const values = (opts && opts.values && typeof opts.values === 'object') ? opts.values : {};
  const allowSensitive = !!(opts && opts.allowSensitive);
  const submit = !!(opts && opts.submit);
  const query = 'input:not([type="hidden"]), textarea, select, [contenteditable="true"], [role="textbox"], [role="combobox"], [role="checkbox"], [role="switch"]';

  // Orthogonal Secret & Payment Denylist (prevents Chromium bug 523229759 priority inversion)
  const SENSITIVE_RE = /\b(pass(word|wd|code)?|cvc|cvv|csc|cc[-_]?csc|security[-_ ]?code|card[-_ ]?verif|cc[-_ ]?num(ber)?|card[-_ ]?num(ber)?|credit[-_ ]?card|otp|totp|2fa|one[-_ ]?time[-_ ]?code|ssn|social[-_ ]?sec|pin)\b/i;

  function isVisible(el) {
    if (!el || !el.isConnected) return false;
    const st = window.getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2;
  }

  function getLabel(el) {
    let lbl = el.getAttribute('aria-label') || el.getAttribute('title') || '';
    if (!lbl && el.id) {
      try {
        const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (l) lbl = l.innerText || l.textContent || '';
      } catch (_) {}
    }
    if (!lbl) {
      const p = el.closest('label');
      if (p) lbl = p.innerText || p.textContent || '';
    }
    return String(lbl).replace(/\s+/g, ' ').trim();
  }

  function isSensitiveField(el, meta) {
    const t = (el.getAttribute('type') || '').toLowerCase();
    const ac = (el.getAttribute('autocomplete') || '').toLowerCase();
    if (t === 'password') return true;
    if (['current-password', 'new-password', 'cc-number', 'cc-csc', 'one-time-code'].includes(ac)) return true;
    const hay = `${meta.name} ${meta.id} ${meta.label} ${meta.placeholder} ${ac}`;
    return SENSITIVE_RE.test(hay);
  }

  function classifyField(el, meta) {
    // Stage 1: Explicit autocomplete attribute
    const ac = (el.getAttribute('autocomplete') || '').trim().toLowerCase();
    if (ac && ac !== 'off' && ac !== 'on') return ac;
    // Stage 2: Local regex heuristics over name/id/label/placeholder/type
    const hay = `${meta.name} ${meta.id} ${meta.label} ${meta.placeholder} ${meta.type}`.toLowerCase();
    if (meta.type === 'email' || /\be[-_ ]?mail\b/.test(hay)) return 'email';
    if (meta.type === 'tel' || /\b(phone|tel|mobile)\b/.test(hay)) return 'tel';
    if (/\b(first[-_ ]?name|given[-_ ]?name|fname)\b/.test(hay)) return 'given-name';
    if (/\b(last[-_ ]?name|family[-_ ]?name|surname|lname)\b/.test(hay)) return 'family-name';
    if (/\b(full[-_ ]?name|your[-_ ]?name|^name$)\b/.test(hay)) return 'name';
    if (/\b(user[-_ ]?name|login|handle)\b/.test(hay)) return 'username';
    if (/\b(zip|postal[-_ ]?code|postcode)\b/.test(hay)) return 'postal-code';
    if (/\b(city|town|locality)\b/.test(hay)) return 'address-level2';
    if (/\b(state|province|region)\b/.test(hay)) return 'address-level1';
    if (/\b(country)\b/.test(hay)) return 'country';
    if (/\b(address|street)\b/.test(hay)) return 'street-address';
    if (/\b(company|org|organization)\b/.test(hay)) return 'organization';
    if (/\b(search|query|q)\b/.test(hay)) return 'search';
    return meta.name || meta.id || meta.label || 'unknown';
  }

  function setNativeValue(el, val) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (type === 'checkbox' || type === 'radio' || el.getAttribute('role') === 'checkbox' || el.getAttribute('role') === 'switch') {
      const want = (val === true || String(val).toLowerCase() === 'true' || String(val) === '1' || String(val).toLowerCase() === 'on');
      const cur = !!(el.checked || el.getAttribute('aria-checked') === 'true');
      if (cur !== want) el.click();
      return String(!!(el.checked || el.getAttribute('aria-checked') === 'true'));
    }
    if (tag === 'select') {
      const want = String(val).trim().toLowerCase();
      let matched = null;
      for (const opt of Array.from(el.options)) {
        if (opt.value.toLowerCase() === want || opt.text.trim().toLowerCase() === want || opt.text.trim().toLowerCase().includes(want)) {
          matched = opt.value;
          break;
        }
      }
      if (matched !== null) {
        const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set;
        if (setter) setter.call(el, matched); else el.value = matched;
        if (el._valueTracker) el._valueTracker.setValue('');
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      }
      return String(el.value || '');
    }
    if (el.isContentEditable) {
      el.focus();
      el.textContent = String(val);
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: String(val) }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return String(el.innerText || el.textContent || '').trim();
    }
    const proto = tag === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    const prev = el.value;
    if (setter) setter.call(el, String(val)); else el.value = String(val);
    if (el._valueTracker) el._valueTracker.setValue(prev);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('blur', { bubbles: true }));
    return String(el.value || '');
  }

  function scanFields() {
    const out = [];
    let ref = 0;
    for (const el of Array.from(document.querySelectorAll(query))) {
      if (!isVisible(el)) continue;
      ref += 1;
      const meta = {
        el,
        ref,
        tag: el.tagName.toLowerCase(),
        type: (el.getAttribute('type') || '').toLowerCase(),
        name: (el.getAttribute('name') || '').trim(),
        id: (el.id || '').trim(),
        label: getLabel(el),
        placeholder: (el.getAttribute('placeholder') || '').trim(),
        testid: (el.getAttribute('data-testid') || '').trim(),
      };
      meta.semantic = classifyField(el, meta);
      meta.sensitive = isSensitiveField(el, meta);
      out.push(meta);
    }
    return out;
  }

  function matchField(key, fields, usedEls) {
    const k = String(key).trim();
    const kl = k.toLowerCase();
    // Exact @ref match
    const refM = k.match(/^@?(\d+)$/);
    if (refM) {
      const rnum = Number(refM[1]);
      return fields.find(f => f.ref === rnum && !usedEls.has(f.el)) || null;
    }
    // Exact name / id / testid / semantic match
    for (const f of fields) {
      if (usedEls.has(f.el)) continue;
      if (f.name.toLowerCase() === kl || f.id.toLowerCase() === kl || f.testid.toLowerCase() === kl || f.semantic.toLowerCase() === kl) {
        return f;
      }
    }
    // Fuzzy label / placeholder contains
    for (const f of fields) {
      if (usedEls.has(f.el)) continue;
      const hay = `${f.label} ${f.placeholder} ${f.name} ${f.id}`.toLowerCase();
      if (hay.includes(kl)) return f;
    }
    return null;
  }

  const remaining = Object.entries(values);
  const usedEls = new Set();
  const filled = [];
  const mismatches = [];
  const blockedSensitive = [];
  const notFound = [];
  const initialCount = scanFields().length;
  let lastForm = null;

  // Up to 2 passes to catch dependent fields revealed after earlier selections (e.g. Country -> State)
  let pending = remaining;
  for (let pass = 0; pass < 2 && pending.length > 0; pass++) {
    const nextPending = [];
    for (const [key, val] of pending) {
      const fields = scanFields();
      const f = matchField(key, fields, usedEls);
      if (!f) {
        nextPending.push([key, val]);
        continue;
      }
      const explicitRef = /^@?\d+$/.test(String(key).trim());
      if (f.sensitive && !allowSensitive && !explicitRef) {
        blockedSensitive.push({ key, field: f.name || f.id || f.label, reason: 'ORTHOGONAL_SENSITIVE_DENYLIST' });
        usedEls.add(f.el);
        continue;
      }
      if (f.el.disabled) {
        nextPending.push([key, val]);
        continue;
      }
      usedEls.add(f.el);
      if (f.el.form) lastForm = f.el.form;
      const readback = setNativeValue(f.el, val);
      const wantStr = (typeof val === 'boolean') ? String(val) : String(val);
      const okMatch = (f.tag === 'select')
        ? (readback.toLowerCase() === wantStr.toLowerCase() || (f.el.selectedOptions[0]?.text || '').trim().toLowerCase().includes(wantStr.toLowerCase()))
        : (readback === wantStr);
      if (okMatch) {
        filled.push({ key, ref: f.ref, field: f.name || f.id || f.label || f.semantic, semantic: f.semantic, verified: true });
      } else {
        mismatches.push({ key, ref: f.ref, expected: wantStr, actual: readback });
      }
    }
    pending = nextPending;
  }

  for (const [k] of pending) notFound.push(k);
  const finalFields = scanFields();
  const newlyRevealed = Math.max(0, finalFields.length - initialCount);

  let submitted = false;
  if (submit && blockedSensitive.length === 0 && mismatches.length === 0) {
    if (lastForm) {
      if (typeof lastForm.requestSubmit === 'function') {
        lastForm.requestSubmit();
      } else {
        lastForm.submit();
      }
      submitted = true;
    } else {
      const btn = document.querySelector('button[type="submit"], input[type="submit"]');
      if (btn && isVisible(btn)) { btn.click(); submitted = true; }
    }
  }

  return {
    ok: mismatches.length === 0 && notFound.length === 0 && blockedSensitive.length === 0,
    filled_count: filled.length,
    filled,
    mismatches,
    blocked_sensitive: blockedSensitive,
    not_found: notFound,
    newly_revealed: newlyRevealed,
    submitted,
    url: location.href,
  };
}
"""

# ---------------------------------------------------------------------------
# Wave 2: Zero-Snap Natural Targeting (find= Stage-1 Scorer + Fail-Closed Margin + ProvDOM)
# ---------------------------------------------------------------------------
FIND_TARGET_JS = r"""
(opts) => {
  const rawQuery = String((opts && opts.query) || '').trim();
  const minScore = Number((opts && opts.minScore) ?? 0.78);
  const minMargin = Number((opts && opts.minMargin) ?? 0.15);
  const pageOrigin = location.origin || '';
  if (!rawQuery) return { ok: false, code: 'EMPTY_QUERY', error: 'find= requires a non-empty query' };

  // Parse optional role prefix like "btn:Run Search", "input:Email", "link:Sign In"
  let roleHint = '';
  let textQuery = rawQuery;
  const roleM = rawQuery.match(/^(btn|button|link|a|input|edit|sel|select|chk|checkbox|radio|tab|menu):(.+)$/i);
  if (roleM) {
    roleHint = roleM[1].toLowerCase();
    textQuery = roleM[2].trim();
  }
  const qNorm = textQuery.toLowerCase().replace(/\s+/g, ' ').trim();
  const qTokens = qNorm.split(/[^a-z0-9]+/).filter(Boolean);

  const querySel = [
    'a[href]', 'button', 'input:not([type="hidden"])', 'textarea', 'select',
    '[role="button"]', '[role="link"]', '[role="tab"]', '[role="menuitem"]',
    '[role="checkbox"]', '[role="radio"]', '[role="combobox"]', '[role="textbox"]',
    '[role="switch"]', '[contenteditable="true"]', '[onclick]',
    'div[tabindex]:not([tabindex="-1"])', 'span[tabindex]:not([tabindex="-1"])'
  ].join(',');

  function isInteractiveVisible(el) {
    if (!el || !el.isConnected) return false;
    if (el.closest('[inert], [hidden], [aria-hidden="true"]')) return false;
    const st = window.getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    return true;
  }

  function normRole(el) {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute('role') || '').toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'button' || role === 'button' || (tag === 'input' && ['submit', 'button', 'reset'].includes(type))) return 'btn';
    if (tag === 'a' || role === 'link') return 'link';
    if (tag === 'select' || role === 'combobox') return 'sel';
    if (type === 'checkbox' || role === 'checkbox' || role === 'switch') return 'chk';
    if (type === 'radio' || role === 'radio') return 'radio';
    if (role === 'tab') return 'tab';
    if (role === 'menuitem') return 'menu';
    if (tag === 'input' || tag === 'textarea' || role === 'textbox' || el.isContentEditable) return 'input';
    return tag;
  }

  function roleCanonical(h) {
    if (['btn', 'button'].includes(h)) return 'btn';
    if (['link', 'a'].includes(h)) return 'link';
    if (['input', 'edit'].includes(h)) return 'input';
    if (['sel', 'select'].includes(h)) return 'sel';
    if (['chk', 'checkbox'].includes(h)) return 'chk';
    return h;
  }

  function getLabel(el) {
    const parts = [];
    const aria = (el.getAttribute('aria-label') || '').trim();
    const ph = (el.getAttribute('placeholder') || '').trim();
    const title = (el.getAttribute('title') || '').trim();
    const testid = (el.getAttribute('data-testid') || '').trim();
    const name = (el.getAttribute('name') || '').trim();
    const ac = (el.getAttribute('autocomplete') || '').trim();
    let forLbl = '';
    if (el.id) {
      try {
        const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (l) forLbl = (l.innerText || l.textContent || '').trim();
      } catch (_) {}
    }
    if (!forLbl) {
      const p = el.closest('label');
      if (p) forLbl = (p.innerText || p.textContent || '').trim();
    }
    const vis = (el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes((el.type || '').toLowerCase()))
      ? (el.value || '').trim()
      : (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    for (const s of [aria, forLbl, vis, ph, title, testid, name, ac]) {
      if (s && !parts.includes(s)) parts.push(s);
    }
    return { primary: aria || forLbl || vis || ph || name || testid || '', fields: parts };
  }

  function getContextHint(el) {
    const row = el.closest('tr, li, article, section, [role="row"], [role="listitem"], [role="dialog"], form');
    if (!row) return '';
    const txt = (row.innerText || row.textContent || '').replace(/\s+/g, ' ').trim();
    return txt.slice(0, 48);
  }

  function getProvenance(el) {
    // ProvDOM script-origin & cross-origin action provenance check
    let taint = 'first_party';
    let targetOrigin = pageOrigin;
    const form = el.form || el.closest('form');
    const actionAttr = form ? (form.getAttribute('action') || '') : '';
    const hrefAttr = el.getAttribute('href') || '';
    const checkUrl = actionAttr || hrefAttr;
    if (checkUrl && /^https?:\/\//i.test(checkUrl)) {
      try {
        const u = new URL(checkUrl, location.href);
        targetOrigin = u.origin;
        if (pageOrigin && u.origin !== pageOrigin) taint = 'untrusted_3p';
      } catch (_) {}
    }
    if (el.closest('[data-st-taint="untrusted_3p"], [data-third-party="true"], .ad, .sponsored')) {
      taint = 'untrusted_3p';
    }
    return { taint, target_origin: targetOrigin, form_action: actionAttr, form_method: form ? (form.method || 'GET').toUpperCase() : '' };
  }

  function scoreText(fields) {
    let best = 0;
    for (const raw of fields) {
      const f = raw.toLowerCase().replace(/\s+/g, ' ').trim();
      if (!f) continue;
      if (f === qNorm) { best = Math.max(best, 0.70); continue; }
      if (f.startsWith(qNorm) || qNorm.startsWith(f)) {
        const ratio = Math.min(f.length, qNorm.length) / Math.max(f.length, qNorm.length);
        best = Math.max(best, 0.56 + 0.12 * ratio);
        continue;
      }
      if (f.includes(qNorm)) {
        const ratio = qNorm.length / Math.max(f.length, 1);
        best = Math.max(best, 0.50 + 0.14 * ratio);
        continue;
      }
      const fTokens = f.split(/[^a-z0-9]+/).filter(Boolean);
      if (qTokens.length && fTokens.length) {
        const setF = new Set(fTokens);
        let inter = 0;
        for (const t of qTokens) if (setF.has(t)) inter++;
        const union = new Set([...qTokens, ...fTokens]).size;
        const jacc = union ? inter / union : 0;
        const cov = inter / qTokens.length;
        best = Math.max(best, 0.65 * (0.6 * cov + 0.4 * jacc));
      }
    }
    return best;
  }

  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;
  const activeModal = document.querySelector('dialog[open], [role="dialog"], [aria-modal="true"]');
  const wantRole = roleHint ? roleCanonical(roleHint) : '';

  const scored = [];
  const allNodes = Array.from(document.querySelectorAll(querySel));
  for (const el of allNodes) {
    if (!isInteractiveVisible(el)) continue;
    const info = getLabel(el);
    const tScore = scoreText(info.fields);
    if (tScore < 0.20) continue;
    const nr = normRole(el);
    let rBonus = 0.14; // default neutral-positive when no explicit role hint
    if (wantRole) {
      rBonus = (nr === wantRole) ? 0.18 : -0.25;
    }
    const r = el.getBoundingClientRect();
    const inVp = r.bottom >= 0 && r.top <= vh && r.right >= 0 && r.left <= vw;
    const inModal = activeModal && activeModal.contains(el);
    const sBonus = (inModal ? 0.12 : (inVp ? 0.12 : 0.04));
    const total = Math.max(0, Math.min(1, tScore + rBonus + sBonus));
    scored.push({ el, score: Number(total.toFixed(4)), role: nr, label: info.primary.slice(0, 60), ctx: getContextHint(el), prov: getProvenance(el) });
  }

  scored.sort((a, b) => b.score - a.score);
  if (!scored.length) {
    return { ok: false, code: 'TARGET_NOT_FOUND', query: rawQuery, error: `No interactive element matching '${rawQuery}'` };
  }

  const top1 = scored[0];
  const top2 = scored.length > 1 ? scored[1] : null;
  const margin = top2 ? Number((top1.score - top2.score).toFixed(4)) : 1.0;

  if (top1.score < minScore || (top2 && margin < minMargin)) {
    const cands = scored.slice(0, 3).map((c, idx) => {
      const refId = `z${idx + 1}`;
      c.el.setAttribute('data-st-zref', refId);
      return { zref: refId, role: c.role, label: c.label, score: c.score, ctx: c.ctx };
    });
    const code = top1.score < minScore ? 'LOW_CONFIDENCE_TARGET' : 'AMBIGUOUS_TARGET';
    return {
      ok: false,
      code,
      query: rawQuery,
      top_score: top1.score,
      margin,
      candidates: cands,
      error: `${code} for '${rawQuery}' (top=${top1.score}, margin=${margin})`,
    };
  }

  // Stamp deterministic temporary marker for zero-round-trip dispatch
  document.querySelectorAll('[data-st-find-hit]').forEach(e => e.removeAttribute('data-st-find-hit'));
  top1.el.setAttribute('data-st-find-hit', '1');
  return {
    ok: true,
    selector: '[data-st-find-hit="1"]',
    role: top1.role,
    label: top1.label,
    score: top1.score,
    margin,
    provenance: top1.prov,
  };
}
"""

# ---------------------------------------------------------------------------
# Wave 3: Out-of-Band Verifiable Action Card (VAC) Inspector
# ---------------------------------------------------------------------------
VAC_INSPECT_JS = r"""
(target) => {
  const IRREVERSIBLE_RE = /\b(pay|purchase|buy\s+now|place\s+order|checkout|confirm\s+payment|transfer|wire|send\s+money|delete|remove\s+account|destroy|revoke|submit\s+order|send\s+email|publish)\b/i;
  let el = null;
  const s = String(target || '').trim();
  const refM = s.match(/^@?(\d+)$/);
  if (refM) {
    el = document.querySelector(`[data-st-ref="${refM[1]}"]`);
  } else if (s) {
    try { el = document.querySelector(s); } catch (_) { el = null; }
  }
  if (!el) return { ok: false, found: false };
  const tag = el.tagName.toLowerCase();
  const type = (el.getAttribute('type') || '').toLowerCase();
  const label = (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('title') || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const href = el.getAttribute('href') || '';
  const form = el.form || el.closest('form');
  const formAction = form ? (form.getAttribute('action') || location.href) : '';
  const formMethod = form ? (form.getAttribute('method') || 'GET').toUpperCase() : '';
  let targetOrigin = location.origin || '';
  let crossOrigin = false;
  const dest = formAction || href;
  if (dest && /^https?:\/\//i.test(dest)) {
    try {
      const u = new URL(dest, location.href);
      targetOrigin = u.origin;
      crossOrigin = Boolean(location.origin && u.origin !== location.origin);
    } catch (_) {}
  }
  const hasPasswordInForm = form ? !!form.querySelector('input[type="password"]') : false;
  const isIrreversible = IRREVERSIBLE_RE.test(label) || (hasPasswordInForm && (type === 'submit' || tag === 'button'));
  return {
    ok: true,
    found: true,
    tag,
    type,
    label,
    page_origin: location.origin || '',
    target_origin: targetOrigin,
    cross_origin: crossOrigin,
    form_action: formAction,
    form_method: formMethod,
    has_password_in_form: hasPasswordInForm,
    is_irreversible: isIrreversible,
  };
}
"""

