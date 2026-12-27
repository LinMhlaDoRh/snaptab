"""Ultra-compact DOM extraction scripts and diffing helpers for minimal token usage."""

from __future__ import annotations

from typing import Any

SNAP_JS = r"""
(opts) => {
  const limit = (opts && opts.limit) || 50;
  const selector = (opts && opts.selector) || null;
  const includeAll = !!(opts && opts.all);
  const includeHrefs = !!(opts && opts.hrefs);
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

  document.querySelectorAll('[data-st-ref]').forEach(el => el.removeAttribute('data-st-ref'));

  const nodes = Array.from(root.querySelectorAll(query));
  const items = [];
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;

  const clean = (s, maxLen = 60) => {
    if (!s) return '';
    const t = String(s).replace(/\s+/g, ' ').trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + '…' : t;
  };

  let ref = 0;
  for (const el of nodes) {
    if (items.length >= limit) break;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) {
      continue;
    }
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    // Skip offscreen / sr-only skip-links that waste top slots
    if (rect.bottom <= 0 || rect.right <= 0) continue;
    if (style.clip === 'rect(0px, 0px, 0px, 0px)' || style.clipPath === 'inset(50%)') continue;

    const inView = rect.bottom >= 0 && rect.top <= vh * 2 && rect.right >= 0 && rect.left <= vw;
    if (opts && opts.viewportOnly && !inView) continue;

    let tag = el.tagName.toLowerCase();
    const type = el.getAttribute('type') || '';
    const role = el.getAttribute('role') || '';
    const aria = el.getAttribute('aria-label') || el.getAttribute('title') || '';
    const placeholder = el.getAttribute('placeholder') || '';
    const text = clean(el.innerText || el.textContent || aria || el.getAttribute('alt') || '');
    const label = text || clean(aria) || clean(placeholder);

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
    items.push(item);
  }

  return {
    url: location.href,
    title: clean(document.title, 80),
    modal: scopedModal,
    total_found: nodes.length,
    shown: items.length,
    items,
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
    return {
        "ok": curr.get("ok", True),
        "diff": True,
        "url": curr.get("url", ""),
        "title": curr.get("title", ""),
        "total_found": curr.get("total_found", 0),
        "shown": len(changed),
        "unchanged": unchanged,
        "items": changed,
    }
