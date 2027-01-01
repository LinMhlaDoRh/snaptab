// SnapTab Bridge — Manifest V3 Service Worker
// Bootstraps session auth via Chrome Native Messaging (com.snaptab.bridge) when registered,
// and connects outbound to ws://127.0.0.1:19226 (snaptab bridge daemon).
// Uses chrome.tabs + chrome.scripting (NO chrome.debugger, NO CDP prompt, NO automation banner).

const NATIVE_HOST_NAME = "com.snaptab.bridge";
let WS_URL = "ws://127.0.0.1:19226";
let bridgeToken = null;
let nativePort = null;
let ws = null;
let connecting = false;
let activeTabId = null;

function initNativeMessaging() {
  if (!chrome.runtime || typeof chrome.runtime.connectNative !== "function") return;
  if (nativePort) return;
  try {
    nativePort = chrome.runtime.connectNative(NATIVE_HOST_NAME);
    nativePort.onMessage.addListener((msg) => {
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "bridge.ready" && msg.ok) {
        if (msg.ws_port) WS_URL = `ws://127.0.0.1:${msg.ws_port}`;
        if (msg.token) bridgeToken = String(msg.token);
        if (!ws || ws.readyState !== WebSocket.OPEN) connect();
      }
    });
    nativePort.onDisconnect.addListener(() => {
      nativePort = null;
    });
  } catch (_) {
    nativePort = null;
  }
}

function setActiveTabId(tabId) {
  activeTabId = tabId;
  try {
    if (chrome.storage && chrome.storage.session) {
      if (tabId == null) chrome.storage.session.remove("stActiveTabId");
      else chrome.storage.session.set({ stActiveTabId: tabId });
    }
  } catch (_) {}
}

async function hydrateActiveTabId() {
  if (activeTabId != null) return activeTabId;
  try {
    if (chrome.storage && chrome.storage.session) {
      const data = await chrome.storage.session.get("stActiveTabId");
      if (data && data.stActiveTabId != null) {
        activeTabId = data.stActiveTabId;
      }
    }
  } catch (_) {}
  return activeTabId;
}

function detectBrowserName() {
  const ua = (navigator.userAgent || "").toLowerCase();
  if (ua.includes("edg/")) return "edge";
  if (navigator.brave) return "brave";
  return "chrome";
}

function setBadge(connected) {
  try {
    chrome.action.setBadgeText({ text: connected ? "ON" : "" });
    chrome.action.setBadgeBackgroundColor({ color: connected ? "#16a34a" : "#6b7280" });
  } catch (_) {}
}

function connect() {
  if (connecting || (ws && ws.readyState === WebSocket.OPEN)) return;
  connecting = true;
  try {
    ws = new WebSocket(WS_URL);
  } catch (_) {
    connecting = false;
    return;
  }

  ws.onopen = () => {
    connecting = false;
    setBadge(true);
    const hello = { type: "hello", browser: detectBrowserName(), version: "1.2.0" };
    if (bridgeToken) hello.token = bridgeToken;
    ws.send(JSON.stringify(hello));
  };

  ws.onmessage = async (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (_) {
      return;
    }
    if (msg.type === "ping") {
      ws.send(JSON.stringify({ type: "pong" }));
      return;
    }
    const { id, op, params } = msg;
    try {
      const result = await handleCommand(op, params || {});
      ws.send(JSON.stringify({ id, ...result }));
    } catch (err) {
      ws.send(JSON.stringify({ id, ok: false, error: String(err && err.message ? err.message : err) }));
    }
  };

  ws.onclose = () => {
    connecting = false;
    ws = null;
    setBadge(false);
    setTimeout(connect, 2000);
  };

  ws.onerror = () => {
    connecting = false;
  };
}

// Track manual tab switches by the user so activeTabId stays fresh across MV3 sleeps
chrome.tabs.onActivated.addListener(({ tabId }) => {
  setActiveTabId(tabId);
});

// Tabs marked "keep" are protected from automatic same-site reuse/navigation
let keptTabIds = new Set();
let keptTabsHydrated = false;
async function hydrateKeptTabs() {
  if (keptTabsHydrated) return;
  keptTabsHydrated = true;
  try {
    if (chrome.storage && chrome.storage.session) {
      const data = await chrome.storage.session.get("stKeptTabs");
      if (data && Array.isArray(data.stKeptTabs)) keptTabIds = new Set(data.stKeptTabs);
    }
  } catch (_) {}
}
function saveKeptTabs() {
  try {
    if (chrome.storage && chrome.storage.session) chrome.storage.session.set({ stKeptTabs: Array.from(keptTabIds) });
  } catch (_) {}
}
function markKeptTab(tabId) {
  if (tabId == null) return;
  keptTabIds.add(tabId);
  saveKeptTabs();
}
chrome.tabs.onRemoved.addListener((tabId) => {
  if (keptTabIds.delete(tabId)) saveKeptTabs();
});

const TRACKING_PARAMS_EXACT = new Set(["fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref", "si"]);
function canonicalUrl(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  try {
    const u = new URL(s);
    if (u.protocol !== "http:" && u.protocol !== "https:") return s.replace(/\/+$/, "").toLowerCase();
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    const port = u.port ? `:${u.port}` : "";
    const path = u.pathname.replace(/\/+$/, "");
    const qs = Array.from(u.searchParams.entries())
      .filter(([k]) => {
        const kl = k.toLowerCase();
        return !(kl.startsWith("utm_") || TRACKING_PARAMS_EXACT.has(kl));
      })
      .sort((a, b) => (a[0] !== b[0] ? a[0].localeCompare(b[0]) : a[1].localeCompare(b[1])));
    const query = qs.length ? "?" + qs.map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&") : "";
    const hash = u.hash && (u.hash.startsWith("#/") || u.hash.startsWith("#!/")) ? u.hash : "";
    return `${u.protocol}//${host}${port}${path}${query}${hash}`;
  } catch (_) {
    return s.replace(/\/+$/, "").toLowerCase();
  }
}
function siteKey(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  try {
    const u = new URL(s);
    if (u.protocol !== "http:" && u.protocol !== "https:") return "";
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    return u.port ? `${host}:${u.port}` : host;
  } catch (_) {
    return "";
  }
}

// Keep service worker awake and auto-reconnect every 15s
chrome.alarms.create("st-keepalive", { periodInMinutes: 0.25 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "st-keepalive") {
    if (ws && ws.readyState === WebSocket.OPEN) {
      try { ws.send(JSON.stringify({ type: "heartbeat" })); } catch (_) {}
    } else {
      connect();
    }
  }
});
chrome.runtime.onStartup.addListener(() => { initNativeMessaging(); connect(); });
chrome.runtime.onInstalled.addListener(() => { initNativeMessaging(); connect(); });
chrome.action.onClicked.addListener(() => { initNativeMessaging(); connect(); });
initNativeMessaging();
connect();

function isInternalUrl(url) {
  if (!url) return true;
  if (/^(chrome|edge|brave|about|chrome-extension|devtools):/i.test(url)) return true;
  if (/^file:.*\.pdf(\?|#|$)/i.test(url)) return true;
  return false;
}

async function getTabs() {
  const tabs = await chrome.tabs.query({});
  return tabs.filter((t) => t.id != null);
}

async function resolveTab(explicitTabId, requireWeb = false) {
  await hydrateActiveTabId();
  const tabs = await getTabs();
  if (explicitTabId != null) {
    const found = tabs.find((t) => t.id === explicitTabId);
    if (found && (!requireWeb || !isInternalUrl(found.url))) return found;
  }
  if (activeTabId != null) {
    const found = tabs.find((t) => t.id === activeTabId);
    if (found && (!requireWeb || !isInternalUrl(found.url))) return found;
  }
  const activeWeb = tabs.find((t) => t.active && !isInternalUrl(t.url));
  if (activeWeb) {
    setActiveTabId(activeWeb.id);
    return activeWeb;
  }
  if (requireWeb) {
    const anyWeb = [...tabs].reverse().find((t) => !isInternalUrl(t.url));
    if (anyWeb) {
      setActiveTabId(anyWeb.id);
      return anyWeb;
    }
    throw new Error("Active tab is an internal browser page. Open or switch to a web tab first.");
  }
  const fallback = tabs.find((t) => t.active) || tabs[0];
  if (!fallback) throw new Error("No open tabs found");
  setActiveTabId(fallback.id);
  return fallback;
}

async function execInTab(tabId, func, args = [], world = "ISOLATED") {
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      func,
      args,
      world,
    });
    return results && results[0] ? results[0].result : null;
  } catch (err) {
    const msg = String(err && err.message ? err.message : err);
    if (/showing error page/i.test(msg)) {
      throw new Error("Active tab is showing a browser error page. Switch tabs (`snaptab --attach tabs` then `tab <idx>`) or run `snaptab --attach reload`.");
    }
    throw err;
  }
}

function waitForTabLoad(tabId, timeoutMs = 20000, expectedUrl = null) {
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      chrome.tabs.onUpdated.removeListener(listener);
      clearTimeout(timer);
      resolve();
    };
    const listener = (id, info) => {
      if (id === tabId && info.status === "complete") finish();
    };
    const timer = setTimeout(finish, timeoutMs);
    chrome.tabs.onUpdated.addListener(listener);
    // Avoid waiting full timeout if the tab already completed loading before listener attached
    chrome.tabs.get(tabId).then((t) => {
      if (!t || t.status !== "complete") return;
      if (!expectedUrl || canonicalUrl(t.url || "") === canonicalUrl(expectedUrl)) finish();
    }).catch(() => {});
  });
}

// --- Injected page helpers ---

function pageSnap(opts) {
  const detail = String((opts && opts.detail) || "summary").toLowerCase();
  const limit = Number((opts && opts.limit) || (detail === "full" ? 120 : 50));
  const selector = (opts && opts.selector) || null;
  const includeAll = !!(opts && opts.all);
  const includeHrefs = !!(opts && opts.hrefs) || detail === "full";
  const viewportOnly = detail === "full" ? false : !!(opts && opts.viewportOnly);
  const only = (opts && opts.only) ? String(opts.only).toLowerCase() : null;
  const matchRaw = (opts && opts.match) ? String(opts.match) : null;
  let matchRe = null;
  if (matchRaw) {
    try { matchRe = new RegExp(matchRaw, "i"); } catch (_) { matchRe = null; }
  }
  const query = [
    "a[href]",
    "button",
    'input:not([type="hidden"])',
    "textarea",
    "select",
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
  ].join(",");

  let flutterA11yEnabled = false;
  const flutterPlaceholder = document.querySelector('flt-semantics-placeholder[aria-label="Enable accessibility"], [aria-label="Enable accessibility"]');
  if (flutterPlaceholder && !document.querySelector("flt-semantics")) {
    try { flutterPlaceholder.click(); flutterA11yEnabled = true; } catch (_) {}
  }

  let webmcp = false;
  let webmcpTools = [];
  try {
    if (typeof navigator !== "undefined" && navigator.modelContext) {
      webmcp = true;
      if (typeof navigator.modelContext.getTools === "function") {
        const t = navigator.modelContext.getTools();
        if (Array.isArray(t)) webmcpTools = t.slice(0, 10).map((x) => String((x && x.name) || x));
      }
    }
  } catch (_) {}

  function getShadow(host) {
    try {
      if (typeof chrome !== "undefined" && chrome.dom && typeof chrome.dom.openOrClosedShadowRoot === "function") {
        return chrome.dom.openOrClosedShadowRoot(host);
      }
    } catch (_) {}
    return host.shadowRoot || null;
  }

  function queryAllDeep(rootNode, sel, includeCustomClickables = false) {
    const out = [];
    const seenNodes = new Set();
    function walk(node) {
      if (!node || !node.querySelectorAll) return;
      for (const el of node.querySelectorAll(sel)) {
        if (!seenNodes.has(el)) { seenNodes.add(el); out.push(el); }
      }
      for (const host of node.querySelectorAll("*")) {
        if (includeCustomClickables && !seenNodes.has(host) && (host.tagName === "DIV" || host.tagName === "SPAN")) {
          if (!host.closest('a[href], button, [role="button"], [role="link"]')) {
            const st = window.getComputedStyle(host);
            const pSt = host.parentElement ? window.getComputedStyle(host.parentElement) : null;
            if (st.cursor === "pointer" && (!pSt || pSt.cursor !== "pointer") && host.childElementCount <= 4) {
              seenNodes.add(host);
              out.push(host);
            }
          }
        }
        const sr = getShadow(host);
        if (sr) walk(sr);
        if (host.tagName === "IFRAME") {
          try { if (host.contentDocument) walk(host.contentDocument); } catch (_) {}
        }
      }
    }
    walk(rootNode);
    return out;
  }

  const clean = (s, maxLen = 60) => {
    if (!s) return "";
    const t = String(s).replace(/[\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ue000-\uf8ff]/g, "").replace(/\s+/g, " ").trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + "…" : t;
  };

  if (detail === "minimal") {
    const lmSel = 'header, nav, main, article, aside, footer, dialog[open], [role="main"], [role="navigation"], [role="dialog"], [role="banner"], [role="contentinfo"]';
    const lmNodes = Array.from(document.querySelectorAll(lmSel));
    const landmarks = [];
    const seenLm = new Set();
    for (const lm of lmNodes) {
      const st = window.getComputedStyle(lm);
      const r = lm.getBoundingClientRect();
      if (st.display === "none" || st.visibility === "hidden" || r.width < 10 || r.height < 10) continue;
      const name = (lm.getAttribute("role") || lm.tagName.toLowerCase()) + (lm.getAttribute("aria-label") ? `(${clean(lm.getAttribute("aria-label"), 24)})` : "");
      const key = `${name}:${Math.round(r.top)}`;
      if (seenLm.has(key)) continue;
      seenLm.add(key);
      const links = lm.querySelectorAll('a[href], [role="link"]').length;
      const buttons = lm.querySelectorAll('button, [role="button"], [role="tab"]').length;
      const inputs = lm.querySelectorAll('input:not([type="hidden"]), textarea, select, [role="textbox"]').length;
      if (links || buttons || inputs) landmarks.push({ landmark: name, links, buttons, inputs });
    }
    return {
      ok: true,
      url: location.href,
      title: clean(document.title, 80),
      detail: "minimal",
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
      if (st.display !== "none" && st.visibility !== "hidden" && r.width >= 100 && r.height >= 60 && m.querySelector(query)) {
        root = m;
        scopedModal = true;
        break;
      }
    }
  }
  if (!root) root = selector ? null : document;
  if (!root) return { ok: false, error: `Selector not found: ${selector}`, items: [] };

  queryAllDeep(document, "[data-st-ref]").forEach((el) => el.removeAttribute("data-st-ref"));
  window.__stRefMeta = {};

  const nodes = queryAllDeep(root, query);
  const items = [];
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;

  function semanticHint(el) {
    const tid = el.getAttribute("data-testid") || el.getAttribute("data-test") || el.id || "";
    if (tid && !/^\d+$/.test(tid)) return clean(tid, 32);
    const cls = typeof el.className === "string" ? el.className : "";
    const tokens = cls.split(/\s+/).filter((c) => c.length >= 4 && !/^(flex|grid|block|inline|hidden|relative|absolute|fixed|w-|h-|p-|px-|py-|m-|mx-|my-|mt-|mb-|ml-|mr-|text-|bg-|border|rounded|shadow|gap-|items-|justify-|col-|row-)/.test(c));
    return tokens.length ? clean(tokens[0], 32) : "";
  }

  function cardMetaFor(el) {
    const card = el.closest('li, article, [role="listitem"], [data-card], .card');
    if (!card || !card.parentElement) return null;
    const sibs = Array.from(card.parentElement.children).filter((c) => c.tagName === card.tagName);
    if (sibs.length < 3) return null;
    const p = card.parentElement;
    const pid = p.id || p.getAttribute("role") || p.tagName.toLowerCase();
    const cardText = clean(card.innerText || card.textContent || "", 90);
    return { group: `${pid}:${card.tagName.toLowerCase()}`, meta: cardText };
  }

  let ref = 0;
  let belowViewport = 0;
  for (const el of nodes) {
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity) === 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    if (rect.bottom <= 0 || rect.right <= 0) continue;
    if (style.clip === "rect(0px, 0px, 0px, 0px)" || style.clipPath === "inset(50%)") continue;

    const inView = rect.bottom >= 0 && rect.top <= vh && rect.right >= 0 && rect.left <= vw;
    if (rect.top > vh) belowViewport += 1;
    if (viewportOnly && !inView) continue;
    if (items.length >= limit) continue;

    let tag = el.tagName.toLowerCase();
    const type = el.getAttribute("type") || "";
    const role = el.getAttribute("role") || "";
    const aria = el.getAttribute("aria-label") || el.getAttribute("title") || "";
    const placeholder = el.getAttribute("placeholder") || "";
    const text = clean(el.innerText || el.textContent || aria || el.getAttribute("alt") || "");
    const hint = !text && !aria && !placeholder ? semanticHint(el) : "";
    const label = text || clean(aria) || clean(placeholder) || hint;

    if (!includeAll && tag === "a" && /^(skip to |jump to |accessibility help)/i.test(label)) continue;

    const isInputLike = tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable;
    const isInputRole = ["textbox", "combobox", "checkbox", "radio", "switch"].includes(role);
    const isButtonLike = tag === "button" || ["button", "tab", "menuitem"].includes(role) || (tag === "input" && ["submit", "button", "reset"].includes(type));
    const isLinkLike = tag === "a" || role === "link";

    if (only === "inputs" && !(isInputLike || isInputRole)) continue;
    if (only === "buttons" && !isButtonLike) continue;
    if (only === "links" && !isLinkLike) continue;

    if (!label && !isInputLike) continue;

    const hrefRaw = tag === "a" ? (el.getAttribute("href") || "") : "";
    const valRaw = (tag === "input" || tag === "textarea" || tag === "select") && type !== "password" ? (el.value || "") : "";
    if (matchRaw) {
      const hay = `${label} ${placeholder} ${valRaw} ${tag} ${role} ${hrefRaw}`;
      const hit = matchRe ? matchRe.test(hay) : hay.toLowerCase().includes(matchRaw.toLowerCase());
      if (!hit) continue;
    }

    if ((tag === "div" || tag === "span") && role === "button") tag = "button";
    else if ((tag === "div" || tag === "span") && role === "link") tag = "a";
    else if ((tag === "div" || tag === "span") && role === "textbox") tag = "input";

    ref += 1;
    el.setAttribute("data-st-ref", String(ref));
    window.__stRefMeta[String(ref)] = {
      tag: el.tagName.toLowerCase(),
      role,
      label: label.toLowerCase(),
      name: (el.getAttribute("name") || el.id || "").toLowerCase(),
    };

    const item = { ref, tag };
    if (type && type !== "text" && !(tag === "button" && type === "button")) item.type = type;
    if (role && role !== tag && !["button", "link", "textbox", "listitem", "generic", "presentation", "none"].includes(role)) item.role = role;
    const cleanVal = clean(valRaw, 40);
    if (label && label !== cleanVal) item.label = label;
    if (placeholder && placeholder !== label) item.placeholder = clean(placeholder, 40);
    if (includeHrefs && tag === "a") {
      if (hrefRaw && !hrefRaw.startsWith("javascript:")) item.href = clean(hrefRaw, 80);
    }
    if (tag === "input" || tag === "textarea" || tag === "select") {
      if (type === "checkbox" || type === "radio") item.checked = !!el.checked;
      else if (type !== "password" && el.value) item.value = clean(el.value, 40);
    }
    if (el.disabled) item.disabled = true;
    if (!includeAll) {
      const cm = cardMetaFor(el);
      if (cm) {
        item.card_group = cm.group;
        let extraMeta = cm.meta || "";
        if (label && extraMeta.toLowerCase().startsWith(label.toLowerCase())) {
          extraMeta = extraMeta.slice(label.length).trim();
        }
        if (extraMeta) item.card_meta = clean(extraMeta, 45);
      }
    }
    items.push(item);
  }

  return {
    ok: true,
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

function pageText(opts) {
  const maxChars = (opts && opts.maxChars) || 3500;
  const selector = (opts && opts.selector) || null;
  let root = selector ? document.querySelector(selector) : null;
  if (!root && !selector) {
    const modals = Array.from(document.querySelectorAll('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]'));
    for (let i = modals.length - 1; i >= 0; i--) {
      const m = modals[i];
      const st = window.getComputedStyle(m);
      const r = m.getBoundingClientRect();
      if (st.display !== "none" && st.visibility !== "hidden" && r.width >= 100 && r.height >= 60 && (m.innerText || "").trim().length > 10) {
        root = m;
        break;
      }
    }
    if (!root) root = document.querySelector('main, article, [role="main"]') || document.body;
  }
  if (!root) {
    return { ok: false, error: `Selector not found: ${selector}`, url: location.href, title: document.title, text: "" };
  }
  const clone = root.cloneNode(true);
  clone
    .querySelectorAll(
      'script, style, noscript, svg, template, iframe, nav, footer, aside, [role="navigation"], [role="banner"], [role="contentinfo"], [aria-hidden="true"]'
    )
    .forEach((el) => el.remove());
  const raw = clone.innerText || clone.textContent || "";
  const lines = [];
  let prev = "";
  for (const line of raw.split(/\r?\n/)) {
    const t = line.replace(/\s+/g, " ").trim();
    if (t && t !== prev) {
      lines.push(t);
      prev = t;
    }
  }
  let text = lines.join("\n");
  const totalChars = text.length;
  const truncated = totalChars > maxChars;
  if (truncated) text = text.slice(0, maxChars) + `\n... [truncated ${maxChars}/${totalChars} chars]`;
  return { ok: true, url: location.href, title: (document.title || "").trim().slice(0, 80), truncated, chars: text.length, text };
}

function pageGrep(opts) {
  const pattern = String((opts && opts.pattern) || "");
  const context = Math.max(0, Number((opts && opts.context) || 0));
  const maxMatches = Math.max(1, Number((opts && opts.maxMatches) || 20));
  const selector = (opts && opts.selector) || null;
  let root = selector ? document.querySelector(selector) : null;
  if (!root && !selector) {
    const modals = Array.from(document.querySelectorAll('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]'));
    for (let i = modals.length - 1; i >= 0; i--) {
      const m = modals[i];
      const st = window.getComputedStyle(m);
      const r = m.getBoundingClientRect();
      if (st.display !== "none" && st.visibility !== "hidden" && r.width >= 100 && r.height >= 60 && (m.innerText || "").trim().length > 10) {
        root = m;
        break;
      }
    }
    if (!root) root = document.querySelector('main, article, [role="main"]') || document.body;
  }
  if (!root) {
    return { ok: false, error: `Selector not found: ${selector}`, url: location.href, title: document.title, lines: [] };
  }

  const clone = root.cloneNode(true);
  clone
    .querySelectorAll(
      'script, style, noscript, svg, template, iframe, nav, footer, aside, [role="navigation"], [role="banner"], [role="contentinfo"], [aria-hidden="true"]'
    )
    .forEach((el) => el.remove());

  const raw = clone.innerText || clone.textContent || "";
  const allLines = [];
  let prev = "";
  for (const line of raw.split(/\r?\n/)) {
    const t = line.replace(/\s+/g, " ").trim();
    if (t && t !== prev) {
      allLines.push(t);
      prev = t;
    }
  }

  let re = null;
  try { re = new RegExp(pattern, "i"); } catch (_) { re = null; }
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
  const lines = sorted.map((i) => {
    const s = allLines[i].length > 180 ? allLines[i].slice(0, 179) + "…" : allLines[i];
    return `L${i + 1}: ${s}`;
  });

  return {
    ok: true,
    url: location.href,
    title: (document.title || "").trim().slice(0, 80),
    total_lines: allLines.length,
    total_matches: matchIndices.length,
    matches_shown: matchesShown,
    lines,
  };
}

function pageForms(opts) {
  const includeAll = !!(opts && opts.all);
  document.querySelectorAll("[data-st-ref]").forEach((el) => el.removeAttribute("data-st-ref"));

  const query = [
    'input:not([type="hidden"])',
    "textarea",
    "select",
    '[contenteditable="true"]',
    '[role="textbox"]',
    '[role="combobox"]',
    '[role="checkbox"]',
    '[role="switch"]',
  ].join(",");

  let root = document;
  let scopedModal = false;
  if (!includeAll) {
    const modals = Array.from(document.querySelectorAll('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]'));
    for (let i = modals.length - 1; i >= 0; i--) {
      const m = modals[i];
      const st = window.getComputedStyle(m);
      const r = m.getBoundingClientRect();
      if (st.display !== "none" && st.visibility !== "hidden" && r.width >= 100 && r.height >= 60 && m.querySelector(query)) {
        root = m;
        scopedModal = true;
        break;
      }
    }
  }

  const clean = (s, maxLen = 60) => {
    if (!s) return "";
    const t = String(s).replace(/\s+/g, " ").trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + "…" : t;
  };

  const nodes = Array.from(root.querySelectorAll(query));
  const fields = [];
  let ref = 0;

  for (const el of nodes) {
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity) === 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;

    ref += 1;
    el.setAttribute("data-st-ref", String(ref));

    const tag = el.tagName.toLowerCase();
    const type = el.getAttribute("type") || "";
    const name = el.getAttribute("name") || el.getAttribute("id") || "";
    const placeholder = el.getAttribute("placeholder") || "";
    let label = el.getAttribute("aria-label") || el.getAttribute("title") || "";
    if (!label && el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = lbl.innerText || lbl.textContent || "";
    }
    if (!label) {
      const parentLbl = el.closest("label");
      if (parentLbl) label = parentLbl.innerText || parentLbl.textContent || "";
    }

    const f = { ref, tag };
    if (type) f.type = type;
    if (name) f.name = clean(name, 40);
    if (label) f.label = clean(label, 50);
    if (placeholder) f.placeholder = clean(placeholder, 40);
    if (el.required || el.getAttribute("aria-required") === "true") f.required = true;
    if (el.disabled) f.disabled = true;

    if (type === "checkbox" || type === "radio" || el.getAttribute("role") === "checkbox" || el.getAttribute("role") === "switch") {
      f.checked = !!(el.checked || el.getAttribute("aria-checked") === "true");
    } else if (type !== "password") {
      const val = el.isContentEditable ? (el.innerText || "") : (el.value || "");
      if (val) f.value = clean(val, 50);
    }

    if (tag === "select") {
      f.options = Array.from(el.options).slice(0, 15).map((o) => ({
        value: clean(o.value, 30),
        text: clean(o.text, 40),
      }));
    }

    fields.push(f);
  }

  return { ok: true, url: location.href, title: clean(document.title, 80), shown: fields.length, fields };
}

function pageTables(opts) {
  const maxTables = Math.max(1, Number((opts && opts.maxTables) || 5));
  const maxRows = Math.max(1, Number((opts && opts.maxRows) || 30));

  const clean = (s, maxLen = 60) => {
    if (!s) return "";
    const t = String(s).replace(/\s+/g, " ").trim();
    return t.length > maxLen ? t.slice(0, maxLen - 1) + "…" : t;
  };

  const allTables = Array.from(document.querySelectorAll("table"));
  const tables = [];

  for (const tbl of allTables) {
    if (tables.length >= maxTables) break;
    const style = window.getComputedStyle(tbl);
    if (style.display === "none" || style.visibility === "hidden") continue;
    const rect = tbl.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;

    const trs = Array.from(tbl.querySelectorAll("tr"));
    const rows = [];
    for (let i = 0; i < Math.min(trs.length, maxRows); i++) {
      const cells = Array.from(trs[i].querySelectorAll("th, td")).map((c) => clean(c.innerText || c.textContent || ""));
      if (cells.some(Boolean)) rows.push(cells);
    }
    if (rows.length > 0) {
      tables.push({ index: tables.length, total_rows: trs.length, rows });
    }
  }

  return { ok: true, url: location.href, title: clean(document.title, 80), shown: tables.length, tables };
}

function pageInteract(action, params) {
  let healed = false;
  function queryOneDeep(rootNode, sel) {
    if (!rootNode || !rootNode.querySelector) return null;
    try {
      const direct = rootNode.querySelector(sel);
      if (direct) return direct;
    } catch (_) { return null; }
    for (const host of rootNode.querySelectorAll("*")) {
      if (host.shadowRoot) {
        const hit = queryOneDeep(host.shadowRoot, sel);
        if (hit) return hit;
      }
      if (host.tagName === "IFRAME") {
        try {
          if (host.contentDocument) {
            const hit = queryOneDeep(host.contentDocument, sel);
            if (hit) return hit;
          }
        } catch (_) {}
      }
    }
    return null;
  }
  function findEl(target) {
    if (target == null) return document.activeElement;
    let s = String(target).trim();
    if (s.startsWith("@")) s = s.slice(1);
    if (/^\d+$/.test(s)) {
      const direct = queryOneDeep(document, `[data-st-ref="${s}"]`);
      if (direct && direct.isConnected) return direct;
      // Stale-ref auto-healing: if React re-rendered the DOM, re-match cached (tag, label/name)
      const meta = window.__stRefMeta && window.__stRefMeta[s];
      if (meta && (meta.label || meta.name)) {
        const cands = Array.from(document.querySelectorAll(meta.tag || "*")).filter((el) => {
          const st = window.getComputedStyle(el);
          const r = el.getBoundingClientRect();
          if (st.display === "none" || st.visibility === "hidden" || r.width < 2 || r.height < 2) return false;
          if (meta.name && (el.getAttribute("name") || el.id || "").toLowerCase() === meta.name) return true;
          const t = (el.innerText || el.textContent || el.getAttribute("aria-label") || el.getAttribute("placeholder") || "").replace(/\s+/g, " ").trim().toLowerCase();
          return meta.label && t === meta.label;
        });
        if (cands.length === 1) {
          cands[0].setAttribute("data-st-ref", s);
          healed = true;
          return cands[0];
        }
      }
      return null;
    }
    if (s.startsWith("text=")) {
      const needle = s.slice(5).toLowerCase();
      const all = document.querySelectorAll("a, button, [role='button'], [role='link'], input, label, span, div");
      for (const el of all) {
        const t = (el.innerText || el.textContent || "").trim().toLowerCase();
        if (t && t.includes(needle)) return el;
      }
      return null;
    }
    return queryOneDeep(document, s);
  }

  function setNativeValue(el, val) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(el, val);
    else el.value = val;
  }

  function fireKey(el, key) {
    const opts = { key, code: key === "Enter" ? "Enter" : key, bubbles: true, cancelable: true };
    el.dispatchEvent(new KeyboardEvent("keydown", opts));
    el.dispatchEvent(new KeyboardEvent("keypress", opts));
    el.dispatchEvent(new KeyboardEvent("keyup", opts));
    if (key === "Enter" && el.form) {
      el.form.requestSubmit ? el.form.requestSubmit() : el.form.submit();
    }
  }

  if (action === "scroll") {
    const dir = params.direction || "down";
    const px = Number(params.px || 800);
    if (dir === "down") window.scrollBy(0, px);
    else if (dir === "up") window.scrollBy(0, -px);
    else if (dir === "top") window.scrollTo(0, 0);
    else if (dir === "bottom") window.scrollTo(0, document.body.scrollHeight);
    return { ok: true, y: Math.round(window.scrollY), h: document.body.scrollHeight };
  }

  const target = params.ref != null ? params.ref : params.target;
  const el = findEl(target);
  if (!el && action !== "press") {
    const refKey = String(target || "").replace(/^@/, "");
    const meta = window.__stRefMeta && window.__stRefMeta[refKey];
    const hint = meta && meta.label ? ` (stale ref for "${meta.label}"; run snap to refresh)` : " (run snap to refresh @refs)";
    return { ok: false, error: `Element not found: ${target}${hint}` };
  }
  const active = el || document.activeElement || document.body;

  if (action === "click") {
    active.scrollIntoView({ block: "center", inline: "center" });
    active.focus && active.focus();
    const richPromptEl = document.querySelector('[data-slate-editor], [contenteditable="true"][role="textbox"]');
    const isRichPromptSubmit =
      active.tagName === "BUTTON" &&
      active.type === "submit" &&
      !active.disabled &&
      !!richPromptEl;
    if (isRichPromptSubmit && params.preferTrusted) {
      richPromptEl.focus && richPromptEl.focus();
      return { ok: true, url: location.href, title: document.title, trustedKey: "Enter" };
    }
    active.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    active.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    active.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
    active.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
    active.click();
    return { ok: true, url: location.href, title: document.title };
  }

  if (action === "hover") {
    active.scrollIntoView({ block: "center", inline: "center" });
    active.dispatchEvent(new PointerEvent("pointerover", { bubbles: true }));
    active.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    active.dispatchEvent(new MouseEvent("mouseenter", { bubbles: true }));
    return { ok: true };
  }

  if (action === "fill" || action === "type") {
    const text = String(params.text ?? "");
    active.scrollIntoView({ block: "center", inline: "center" });
    active.focus && active.focus();
    const isCE = active.isContentEditable || active.getAttribute("contenteditable") === "true";
    if (isCE) {
      const isSlate = active.hasAttribute("data-slate-editor") || !!active.closest("[data-slate-editor]");
      const sel = window.getSelection();
      if (sel) {
        const range = document.createRange();
        range.selectNodeContents(active);
        if (action === "type" && !params.clear) range.collapse(false);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      if (isSlate) {
        if ((action === "fill" || params.clear) && (active.innerText || "").trim()) {
          active.dispatchEvent(new InputEvent("beforeinput", {
            inputType: "deleteContentBackward",
            bubbles: true,
            cancelable: true,
            composed: true,
          }));
        }
        const dt = new DataTransfer();
        dt.setData("text/plain", text);
        active.dispatchEvent(new InputEvent("beforeinput", {
          inputType: "insertFromPaste",
          dataTransfer: dt,
          bubbles: true,
          cancelable: true,
          composed: true,
        }));
      } else {
        if (action === "fill" || params.clear) {
          document.execCommand("selectAll", false, null);
          document.execCommand("delete", false, null);
        }
        const ok = document.execCommand("insertText", false, text);
        if (!ok) {
          const dt = new DataTransfer();
          dt.setData("text/plain", text);
          active.dispatchEvent(new InputEvent("beforeinput", {
            inputType: "insertFromPaste",
            dataTransfer: dt,
            bubbles: true,
            cancelable: true,
            composed: true,
          }));
        }
        active.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
      }
    } else {
      const nextVal = action === "type" && !params.clear ? (active.value || "") + text : text;
      setNativeValue(active, nextVal);
      active.dispatchEvent(new Event("input", { bubbles: true }));
      active.dispatchEvent(new Event("change", { bubbles: true }));
    }
    if (params.submit) {
      const isRichPrompt = isCE && (active.hasAttribute("data-slate-editor") || !!active.closest("[data-slate-editor]") || active.getAttribute("role") === "textbox");
      if (isRichPrompt && params.preferTrusted) {
        return { ok: true, url: location.href, title: document.title, trustedKey: "Enter" };
      }
      fireKey(active, "Enter");
    }
    return { ok: true, url: location.href };
  }

  if (action === "select") {
    active.scrollIntoView({ block: "center", inline: "center" });
    active.value = String(params.value ?? "");
    active.dispatchEvent(new Event("input", { bubbles: true }));
    active.dispatchEvent(new Event("change", { bubbles: true }));
    return { ok: true };
  }

  if (action === "press") {
    const key = String(params.key || "Enter");
    const isRichPrompt = active.hasAttribute("data-slate-editor") || !!active.closest("[data-slate-editor]") || (active.isContentEditable && active.getAttribute("role") === "textbox");
    if (params.preferTrusted && key === "Enter" && isRichPrompt) {
      active.focus && active.focus();
      return { ok: true, url: location.href, title: document.title, trustedKey: "Enter" };
    }
    fireKey(active, key);
    return { ok: true, url: location.href, title: document.title };
  }

  return { ok: false, error: `Unsupported action: ${action}` };
}

function pageSettle(opts) {
  return new Promise((resolve) => {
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
    if (target) observer.observe(target, { childList: true, subtree: true });
    idleTimer = setTimeout(finish, idleMs);
    maxTimer = setTimeout(finish, maxMs);
  });
}

async function pageDismissCookies(opts) {
  const cachedSelectors = Array.isArray(opts && opts.cachedSelectors) ? opts.cachedSelectors : [];
  const isVisible = (el) => {
    if (!el || !el.isConnected) return false;
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) === 0) return false;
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
    const tid = el.getAttribute("data-testid") || el.getAttribute("data-test") || "";
    if (tid) return `[data-testid="${tid.replace(/"/g, '\\"')}"]`;
    if (el.id && !/^\d+$/.test(el.id)) return `#${CSS.escape(el.id)}`;
    const aria = el.getAttribute("aria-label") || "";
    if (aria) return `${el.tagName.toLowerCase()}[aria-label="${aria.replace(/"/g, '\\"')}"]`;
    const txt = (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim();
    return txt ? `text=${txt.slice(0, 50)}` : "";
  };
  for (const sel of cachedSelectors) {
    let el = null;
    try {
      if (sel.startsWith("text=")) {
        const needle = sel.slice(5).toLowerCase();
        el = Array.from(document.querySelectorAll('button, a, [role="button"]')).find(
          (c) => isVisible(c) && (c.innerText || c.textContent || "").trim().toLowerCase().includes(needle)
        );
      } else el = document.querySelector(sel);
    } catch (_) { el = null; }
    if (el && isVisible(el)) {
      el.click();
      const dismissed = await waitDismissed(el);
      return { ok: true, dismissed, clicked: true, from_cache: true, selector: sel, url: location.href };
    }
  }
  const containerSel = [
    '[id*="cookie" i]', '[class*="cookie" i]', '[id*="consent" i]', '[class*="consent" i]',
    '[id*="gdpr" i]', '[class*="gdpr" i]', '[id*="onetrust" i]', '[aria-label*="cookie" i]',
    '[aria-label*="consent" i]', "dialog[open]", '[role="dialog"]', '[role="alertdialog"]',
  ].join(",");
  const cookieHintRe = /(cookie|consent|gdpr|privacy|tracking|we use cookies)/i;
  const rejectRe = /^(reject all|decline all|decline|reject|refuse all|only necessary|necessary only|essential only)$/i;
  const acceptRe = /^(accept all|accept cookies|accept|allow all|i agree|agree|got it|ok|continue)$/i;
  const containers = Array.from(document.querySelectorAll(containerSel)).filter((c) => {
    if (!isVisible(c)) return false;
    const txt = (c.innerText || c.textContent || "").slice(0, 1200);
    return cookieHintRe.test(txt) || cookieHintRe.test(c.id || "") || cookieHintRe.test(String(c.className || ""));
  });
  let bestBtn = null;
  let bestScore = 0;
  for (const box of containers) {
    for (const btn of box.querySelectorAll('button, a[role="button"], [role="button"], input[type="button"], input[type="submit"]')) {
      if (!isVisible(btn)) continue;
      const label = (btn.innerText || btn.textContent || btn.getAttribute("aria-label") || btn.value || "").replace(/\s+/g, " ").trim();
      if (!label || label.length > 40) continue;
      let score = 0;
      if (rejectRe.test(label)) score = 10;
      else if (acceptRe.test(label)) score = 8;
      if (score > bestScore) { bestScore = score; bestBtn = btn; }
    }
  }
  if (!bestBtn) return { ok: true, dismissed: false, url: location.href };
  const sel = durableSel(bestBtn);
  const label = (bestBtn.innerText || bestBtn.textContent || bestBtn.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
  bestBtn.click();
  const dismissed = await waitDismissed(bestBtn);
  return { ok: true, dismissed, clicked: true, label, selector: sel, url: location.href };
}

function pageInspectTarget(target) {
  function queryOneDeep(rootNode, sel) {
    if (!rootNode || !rootNode.querySelector) return null;
    try {
      const direct = rootNode.querySelector(sel);
      if (direct) return direct;
    } catch (_) { return null; }
    for (const host of rootNode.querySelectorAll("*")) {
      if (host.shadowRoot) {
        const hit = queryOneDeep(host.shadowRoot, sel);
        if (hit) return hit;
      }
      if (host.tagName === "IFRAME") {
        try {
          if (host.contentDocument) {
            const hit = queryOneDeep(host.contentDocument, sel);
            if (hit) return hit;
          }
        } catch (_) {}
      }
    }
    return null;
  }
  let s = String(target == null ? "" : target).trim();
  if (s.startsWith("@")) s = s.slice(1);
  let el = null;
  if (/^\d+$/.test(s)) el = queryOneDeep(document, `[data-st-ref="${s}"]`);
  else if (s.startsWith("text=")) {
    const needle = s.slice(5).toLowerCase();
    for (const cand of document.querySelectorAll("a, button, [role='button'], [role='link'], input, label, span, div")) {
      const t = (cand.innerText || cand.textContent || "").trim().toLowerCase();
      if (t && t.includes(needle)) { el = cand; break; }
    }
  } else if (s) {
    el = queryOneDeep(document, s);
  }
  if (!el) return { ok: false, error: `Element not found: ${target}` };
  return {
    ok: true,
    url: location.href,
    meta: {
      tag: (el.tagName || "").toLowerCase(),
      id: el.id || "",
      testid: el.getAttribute("data-testid") || el.getAttribute("data-test") || "",
      name: el.getAttribute("name") || "",
      aria_label: el.getAttribute("aria-label") || el.getAttribute("title") || "",
      placeholder: el.getAttribute("placeholder") || "",
      role: el.getAttribute("role") || "",
      label: String(el.innerText || el.textContent || el.getAttribute("aria-label") || el.getAttribute("placeholder") || "").replace(/\s+/g, " ").trim().slice(0, 60),
      is_password: (el.getAttribute("type") || "").toLowerCase() === "password",
    },
  };
}

function pageEval(expr) {
  try {
    const val = (0, eval)(expr);
    return { ok: true, result: val };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  }
}

function pageUpload(opts) {
  try {
    const target = opts.target != null ? String(opts.target).trim() : "";
    let input = null;
    if (target) {
      let s = target.startsWith("@") ? target.slice(1) : target;
      if (/^\d+$/.test(s)) input = document.querySelector(`[data-st-ref="${s}"]`);
      if (!input) input = document.querySelector(target);
    }
    if (!input || input.tagName !== "INPUT" || input.type !== "file") {
      const allFileInputs = Array.from(document.querySelectorAll('input[type="file"]'));
      if (!allFileInputs.length) {
        return { ok: false, error: "No <input type=\"file\"> found on page. Click the upload/media trigger first if it renders lazily." };
      }
      const mime = String(opts.mime || "");
      const ext = String(opts.filename || "").split(".").pop().toLowerCase();
      input =
        allFileInputs.find((el) => {
          const acc = (el.accept || "").toLowerCase();
          if (!acc) return true;
          if (mime && acc.includes(mime.split("/")[0] + "/")) return true;
          if (ext && acc.includes("." + ext)) return true;
          return false;
        }) || allFileInputs[0];
    }
    const bin = atob(String(opts.base64 || ""));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const file = new File([bytes], String(opts.filename || "upload.bin"), {
      type: String(opts.mime || "application/octet-stream"),
    });
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return {
      ok: true,
      filename: file.name,
      size: file.size,
      mime: file.type,
      accept: input.accept || "",
    };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  }
}

async function pageFetch(opts) {
  try {
    const url = String(opts.url || "");
    const method = String(opts.method || "GET").toUpperCase();
    const headers = opts.headers || {};
    const maxChars = Number(opts.maxChars || 3500);
    const init = { method, credentials: "include", headers };
    if (opts.body != null && method !== "GET" && method !== "HEAD") {
      init.body = typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
    }
    const resp = await fetch(url, init);
    const ct = (resp.headers && resp.headers.get("content-type")) || "";
    const text = await resp.text();
    const truncated = text.length > maxChars;
    const body = truncated ? text.slice(0, maxChars) + `\n... [truncated ${maxChars}/${text.length} chars]` : text;
    return {
      ok: resp.ok,
      status: resp.status,
      content_type: ct,
      url: resp.url || url,
      truncated,
      body,
    };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  }
}

// --- Command router ---

async function handleCommand(op, params) {
  if (op === "ping") {
    const tabs = await getTabs();
    const cur = tabs.find((t) => t.id === activeTabId) || tabs.find((t) => t.active) || tabs[0];
    return {
      ok: true,
      channel: "extension",
      browser: detectBrowserName(),
      headed: true,
      tabs: tabs.length,
      url: cur ? cur.url || "" : "",
    };
  }

  if (op === "reload_extension") {
    setTimeout(() => { try { chrome.runtime.reload(); } catch (_) {} }, 150);
    return { ok: true, reloading: true };
  }

  if (op === "tabs") {
    const tabs = await getTabs();
    let activeIdx = tabs.findIndex((t) => t.id === activeTabId);
    if (activeIdx < 0) activeIdx = Math.max(0, tabs.findIndex((t) => t.active));
    return {
      ok: true,
      active: activeIdx,
      tabs: tabs.map((t, i) => ({ index: i, id: t.id, title: t.title || "", url: t.url || "" })),
    };
  }

  if (op === "tab") {
    const tabs = await getTabs();
    const target = String(params.index ?? "").trim();
    let idx = -1;
    if (/^\d+$/.test(target)) {
      idx = parseInt(target, 10);
      if (idx < 0 || idx >= tabs.length) {
        return { ok: false, error: `Tab index out of range: ${idx} (0..${tabs.length - 1})` };
      }
    } else {
      const needle = target.toLowerCase();
      idx = tabs.findIndex(
        (t) => (t.title || "").toLowerCase().includes(needle) || (t.url || "").toLowerCase().includes(needle)
      );
      if (idx < 0) return { ok: false, error: `No open tab matching '${target}'` };
    }
    const tab = tabs[idx];
    setActiveTabId(tab.id);
    await chrome.tabs.update(tab.id, { active: true });
    if (tab.windowId != null) {
      try { await chrome.windows.update(tab.windowId, { focused: true }); } catch (_) {}
    }
    if (params.keep) markKeptTab(tab.id);
    return { ok: true, index: idx, tab_id: tab.id, title: tab.title || "", url: tab.url || "" };
  }

  if (op === "newtab") {
    let url = params.url || undefined;
    if (url && !/^(https?:|file:|about:|chrome:)/i.test(url)) url = "https://" + url;
    const tab = await chrome.tabs.create({ url, active: true });
    setActiveTabId(tab.id);
    if (url) await waitForTabLoad(tab.id, 15000);
    const updated = await chrome.tabs.get(tab.id);
    const tabs = await getTabs();
    const idx = tabs.findIndex((t) => t.id === tab.id);
    return { ok: true, index: idx, tab_id: tab.id, title: updated.title || "", url: updated.url || "" };
  }

  if (op === "closetab") {
    const tabs = await getTabs();
    let tab;
    if (params.index != null) {
      const idx = parseInt(params.index, 10);
      tab = tabs[idx];
    } else {
      tab = await resolveTab();
    }
    if (tab) {
      await chrome.tabs.remove(tab.id);
      if (activeTabId === tab.id) setActiveTabId(null);
    }
    return { ok: true, remaining: (await getTabs()).length };
  }

  if (op === "open" || op === "goto") {
    let url = params.url;
    if (!/^(https?:|file:|about:)/i.test(url)) url = "https://" + url;
    const tab = await resolveTab();
    await chrome.tabs.update(tab.id, { url, active: true });
    await waitForTabLoad(tab.id, 20000);
    const updated = await chrome.tabs.get(tab.id);
    const res = { ok: true, url: updated.url || "", title: updated.title || "" };
    if (params.snap) {
      const snapRes = await execInTab(tab.id, pageSnap, [
        {
          detail: params.detail || "summary",
          limit: params.limit || 50,
          viewportOnly: !!params.viewport_only,
          all: !!params.all,
          hrefs: !!params.hrefs,
          match: params.match || null,
          only: params.only || null,
        },
      ]);
      if (snapRes) snapRes.tab_id = tab.id;
      res.snap = snapRes;
    }
    return res;
  }

  if (op === "back") {
    const tab = await resolveTab(null, true);
    await chrome.tabs.goBack(tab.id);
    await waitForTabLoad(tab.id, 10000);
    const updated = await chrome.tabs.get(tab.id);
    return { ok: true, url: updated.url || "", title: updated.title || "" };
  }

  if (op === "forward") {
    const tab = await resolveTab(null, true);
    await chrome.tabs.goForward(tab.id);
    await waitForTabLoad(tab.id, 10000);
    const updated = await chrome.tabs.get(tab.id);
    return { ok: true, url: updated.url || "", title: updated.title || "" };
  }

  if (op === "reload") {
    const tab = await resolveTab(null, true);
    await chrome.tabs.reload(tab.id);
    await waitForTabLoad(tab.id, 15000);
    const updated = await chrome.tabs.get(tab.id);
    return { ok: true, url: updated.url || "", title: updated.title || "" };
  }

  if (op === "snap") {
    const tab = await resolveTab(null, true);
    const res = await execInTab(tab.id, pageSnap, [
      {
        detail: params.detail || "summary",
        limit: params.limit || 50,
        selector: params.selector || null,
        viewportOnly: !!params.viewport_only,
        all: !!params.all,
        hrefs: !!params.hrefs,
        match: params.match || null,
        only: params.only || null,
      },
    ]);
    if (res) res.tab_id = tab.id;
    return res;
  }

  if (op === "text") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageText, [
      { maxChars: params.max_chars || 3500, selector: params.selector || null },
    ]);
  }

  if (op === "grep") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageGrep, [
      {
        pattern: params.pattern || "",
        context: params.context || 0,
        maxMatches: params.max_matches || 20,
        selector: params.selector || null,
      },
    ]);
  }

  if (op === "forms") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageForms, [{ all: !!params.all }]);
  }

  if (op === "form_fill") {
    const tab = await resolveTab(null, true);
    const vals = typeof params.values === "string" ? JSON.parse(params.values) : (params.values || {});
    return await execInTab(
      tab.id,
      (opts) => {
        const values = (opts && opts.values) || {};
        const allowSensitive = !!(opts && opts.allowSensitive);
        const submit = !!(opts && opts.submit);
        const SENSITIVE_RE = /\b(pass(word|wd|code)?|cvc|cvv|csc|security[-_ ]?code|card[-_ ]?verif|cc[-_ ]?num|card[-_ ]?num|otp|totp|2fa|ssn)\b/i;
        const q = 'input:not([type="hidden"]), textarea, select, [contenteditable="true"]';
        const filled = [], mismatches = [], blockedSensitive = [], notFound = [];
        const used = new Set();
        let lastForm = null;
        for (const [k, v] of Object.entries(values)) {
          const kl = String(k).toLowerCase();
          const els = Array.from(document.querySelectorAll(q)).filter((el) => {
            const st = window.getComputedStyle(el);
            const r = el.getBoundingClientRect();
            return st.display !== "none" && st.visibility !== "hidden" && r.width >= 2 && r.height >= 2 && !used.has(el);
          });
          const hit = els.find((el) => {
            const hay = `${el.name || ""} ${el.id || ""} ${el.getAttribute("aria-label") || ""} ${el.placeholder || ""} ${el.autocomplete || ""}`.toLowerCase();
            return (el.name || "").toLowerCase() === kl || (el.id || "").toLowerCase() === kl || hay.includes(kl);
          });
          if (!hit) { notFound.push(k); continue; }
          const hay = `${hit.name || ""} ${hit.id || ""} ${hit.getAttribute("aria-label") || ""} ${hit.autocomplete || ""}`;
          if (((hit.type || "").toLowerCase() === "password" || SENSITIVE_RE.test(hay)) && !allowSensitive) {
            blockedSensitive.push({ key: k, reason: "ORTHOGONAL_SENSITIVE_DENYLIST" });
            used.add(hit);
            continue;
          }
          used.add(hit);
          if (hit.form) lastForm = hit.form;
          const proto = hit.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : (hit.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype);
          const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
          const prev = hit.value;
          if (setter) setter.call(hit, String(v)); else hit.value = String(v);
          if (hit._valueTracker) hit._valueTracker.setValue(prev);
          hit.dispatchEvent(new Event("input", { bubbles: true }));
          hit.dispatchEvent(new Event("change", { bubbles: true }));
          if (String(hit.value) === String(v)) filled.push({ key: k, verified: true });
          else mismatches.push({ key: k, expected: String(v), actual: String(hit.value) });
        }
        let submitted = false;
        if (submit && !mismatches.length && !blockedSensitive.length && lastForm) {
          if (typeof lastForm.requestSubmit === "function") lastForm.requestSubmit(); else lastForm.submit();
          submitted = true;
        }
        return { ok: !mismatches.length && !notFound.length && !blockedSensitive.length, filled_count: filled.length, filled, mismatches, blocked_sensitive: blockedSensitive, not_found: notFound, submitted, url: location.href };
      },
      [{ values: vals, submit: !!params.submit, allowSensitive: !!params.allow_sensitive }]
    );
  }

  if (op === "find") {
    const tab = await resolveTab(null, true);
    const q = String(params.query || params.target || "").replace(/^find=/i, "").trim();
    return await execInTab(
      tab.id,
      (opts) => {
        const qNorm = String(opts.query || "").toLowerCase().trim();
        const sel = 'a[href], button, input:not([type="hidden"]), textarea, select, [role="button"], [role="link"]';
        const scored = [];
        for (const el of Array.from(document.querySelectorAll(sel))) {
          const st = window.getComputedStyle(el);
          const r = el.getBoundingClientRect();
          if (st.display === "none" || st.visibility === "hidden" || r.width < 2 || r.height < 2) continue;
          const lbl = (el.getAttribute("aria-label") || el.innerText || el.placeholder || el.name || "").replace(/\s+/g, " ").trim();
          const fl = lbl.toLowerCase();
          let s = 0;
          if (fl === qNorm) s = 0.96;
          else if (fl.startsWith(qNorm)) s = 0.85;
          else if (fl.includes(qNorm)) s = 0.78;
          if (s >= 0.5) scored.push({ el, score: s, label: lbl.slice(0, 60), tag: el.tagName.toLowerCase() });
        }
        scored.sort((a, b) => b.score - a.score);
        if (!scored.length) return { ok: false, code: "TARGET_NOT_FOUND", error: `No match for '${opts.query}'` };
        const margin = scored.length > 1 ? Number((scored[0].score - scored[1].score).toFixed(4)) : 1.0;
        if (scored[0].score < opts.minScore || (scored.length > 1 && margin < opts.minMargin)) {
          return { ok: false, code: "AMBIGUOUS_TARGET", margin, candidates: scored.slice(0, 3).map((c, i) => ({ zref: `z${i + 1}`, label: c.label, score: c.score })) };
        }
        document.querySelectorAll("[data-st-find-hit]").forEach((e) => e.removeAttribute("data-st-find-hit"));
        scored[0].el.setAttribute("data-st-find-hit", "1");
        return { ok: true, selector: '[data-st-find-hit="1"]', label: scored[0].label, score: scored[0].score, margin };
      },
      [{ query: q, minScore: Number(params.min_score ?? 0.78), minMargin: Number(params.min_margin ?? 0.15) }]
    );
  }

  if (op === "tables") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageTables, [
      { maxTables: params.max_tables || 5, maxRows: params.max_rows || 30 },
    ]);
  }

  if (["click", "hover", "fill", "type", "select", "press", "scroll"].includes(op)) {
    const tab = await resolveTab(null, true);
    const effParams = { ...params };
    if (Array.isArray(effParams.selector_candidates) && effParams.selector_candidates.length) {
      const requireEnabled = op !== "press";
      const foundSel = await execInTab(
        tab.id,
        (cands, needEnabled) => {
          const interactable = (el) => {
            if (!el || !el.isConnected) return false;
            if (el.closest("[inert], [hidden], [aria-hidden='true']")) return false;
            if (needEnabled && (el.disabled || el.getAttribute("aria-disabled") === "true")) return false;
            const st = window.getComputedStyle(el);
            if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) < 0.05) return false;
            const r = el.getBoundingClientRect();
            return r.width >= 2 && r.height >= 2;
          };
          for (const raw of cands) {
            const s = String(raw || "").trim();
            if (!s) continue;
            let el = null;
            try {
              if (/^@?\d+$/.test(s)) {
                const cand = document.querySelector(`[data-st-ref="${s.replace(/^@/, "")}"]`);
                if (interactable(cand)) el = cand;
              } else if (s.startsWith("text=")) {
                const needle = s.slice(5).toLowerCase();
                el = Array.from(document.querySelectorAll('a, button, [role="button"], input, [role="link"]')).find(
                  (c) => interactable(c) && ((c.innerText || c.value || c.textContent || "").toLowerCase().includes(needle))
                ) || null;
              } else {
                const all = document.querySelectorAll(s);
                for (let i = 0; i < Math.min(all.length, 10); i++) {
                  if (interactable(all[i])) { el = all[i]; break; }
                }
              }
            } catch (_) { el = null; }
            if (el) {
              document.querySelectorAll("[data-st-cand-hit]").forEach((e) => e.removeAttribute("data-st-cand-hit"));
              el.setAttribute("data-st-cand-hit", "1");
              return s;
            }
          }
          return null;
        },
        [effParams.selector_candidates, requireEnabled]
      );
      if (!foundSel) return { ok: false, code: "CACHE_MISS", error: "No live visible cached selector matched" };
      effParams.target = '[data-st-cand-hit="1"]';
      delete effParams.ref;
      effParams._selector_used = foundSel;
    }
    const rawTarget = String(effParams.ref != null ? effParams.ref : (effParams.target || "")).trim();
    if ((op === "click" || op === "fill") && /^find=/i.test(rawTarget)) {
      const findRes = await handleOp("find", {
        query: rawTarget.slice(5).trim(),
        min_score: effParams.min_score ?? 0.78,
        min_margin: effParams.min_margin ?? 0.15,
      });
      if (!findRes || !findRes.ok) return findRes;
      effParams.target = findRes.selector;
      delete effParams.ref;
    } else if ((op === "click" || op === "fill") && /^@?z\d+$/i.test(rawTarget)) {
      effParams.target = `[data-st-zref="${rawTarget.replace(/^@/, "").toLowerCase()}"]`;
      delete effParams.ref;
    }
    const res = await execInTab(tab.id, pageInteract, [op, effParams]);
    if (res && res.ok && effParams._selector_used) res.selector_used = effParams._selector_used;
    if (res && res.ok && res.trustedKey) {
      try {
        await chrome.tabs.update(tab.id, { active: true });
        if (tab.windowId != null) await chrome.windows.update(tab.windowId, { focused: true });
      } catch (_) {}
    }
    if (params.settle) {
      try {
        await execInTab(tab.id, pageSettle, [{ idleMs: Number(params.idle_ms || 150), maxMs: Number(params.max_ms || 3000) }]);
      } catch (_) {}
    } else if (params.wait_ms) {
      await new Promise((r) => setTimeout(r, Number(params.wait_ms)));
    }
    if (op === "click" || op === "press") {
      try {
        const updated = await chrome.tabs.get(tab.id);
        if (res && res.ok) {
          res.url = updated.url || res.url;
          res.title = updated.title || res.title;
        }
      } catch (_) {}
    }
    return res || { ok: true };
  }

  if (op === "wait") {
    const tab = await resolveTab(null, !!params.selector);
    if (params.selector) {
      const sel = String(params.selector);
      const timeoutMs = Number(params.timeout || 15000);
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        const found = await execInTab(tab.id, (s) => !!document.querySelector(s), [sel]);
        if (found) return { ok: true, url: tab.url || "" };
        await new Promise((r) => setTimeout(r, 200));
      }
      return { ok: false, error: `Timeout waiting for selector: ${sel}` };
    }
    const ms = Number(params.ms || 1000);
    await new Promise((r) => setTimeout(r, ms));
    return { ok: true, url: tab.url || "" };
  }

  if (op === "assert") {
    const tab = await resolveTab(null, true);
    const urlContains = params.url_contains || null;
    const textContains = params.text_contains || null;
    const exists = params.exists || null;
    if (!urlContains && !textContains && !exists) {
      return { ok: false, error: "assert requires at least one of url_contains, text_contains, or exists" };
    }
    const timeoutMs = Math.max(100, Number(params.timeout_ms || 5000));
    const pollMs = Math.max(50, Number(params.poll_ms || 200));
    const deadline = Date.now() + timeoutMs;
    let lastReason = "assertion failed";
    while (true) {
      const updated = await chrome.tabs.get(tab.id);
      const curUrl = updated.url || "";
      let okAll = true;
      if (urlContains && !curUrl.toLowerCase().includes(String(urlContains).toLowerCase())) {
        okAll = false;
        lastReason = `URL '${curUrl}' does not contain '${urlContains}'`;
      }
      if (okAll && (exists || textContains)) {
        const check = await execInTab(
          tab.id,
          (ex, tc) => {
            function qDeep(rootNode, sel) {
              if (!rootNode || !rootNode.querySelector) return null;
              try { const d = rootNode.querySelector(sel); if (d) return d; } catch (_) { return null; }
              for (const h of rootNode.querySelectorAll("*")) {
                if (h.shadowRoot) { const hit = qDeep(h.shadowRoot, sel); if (hit) return hit; }
                if (h.tagName === "IFRAME") { try { if (h.contentDocument) { const hit = qDeep(h.contentDocument, sel); if (hit) return hit; } } catch (_) {} }
              }
              return null;
            }
            if (ex) {
              const s = String(ex).trim().replace(/^@/, "");
              const el = /^\d+$/.test(s) ? qDeep(document, `[data-st-ref="${s}"]`) : qDeep(document, s);
              if (!el) return { ok: false, reason: `Target does not exist: ${ex}` };
            }
            if (tc) {
              const txt = (document.body && (document.body.innerText || document.body.textContent)) || "";
              if (!txt.toLowerCase().includes(String(tc).toLowerCase())) {
                return { ok: false, reason: `Page text does not contain '${tc}'` };
              }
            }
            return { ok: true };
          },
          [exists, textContains]
        );
        if (!check || !check.ok) {
          okAll = false;
          lastReason = (check && check.reason) || "assertion failed";
        }
      }
      if (okAll) return { ok: true, asserted: true, url: curUrl };
      if (Date.now() >= deadline) {
        return { ok: false, error: `Assertion failed after ${timeoutMs}ms: ${lastReason}`, url: curUrl };
      }
      await new Promise((r) => setTimeout(r, pollMs));
    }
  }

  if (op === "screenshot") {
    const tab = await resolveTab(null, true);
    await chrome.tabs.update(tab.id, { active: true });
    if (tab.windowId != null) {
      try { await chrome.windows.update(tab.windowId, { focused: true }); } catch (_) {}
    }
    const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
    return { ok: true, data_url: dataUrl };
  }

  if (op === "eval") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageEval, [params.js], "MAIN");
  }

  if (op === "inspect_target") {
    const tab = await resolveTab(null, true);
    const target = params.ref != null ? params.ref : params.target;
    return await execInTab(tab.id, pageInspectTarget, [target], "ISOLATED");
  }

  if (op === "dismiss_cookies") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageDismissCookies, [{ cachedSelectors: params.cached_selectors || [] }], "ISOLATED");
  }

  if (op === "upload") {
    const tab = await resolveTab(null, true);
    return await execInTab(
      tab.id,
      pageUpload,
      [
        {
          target: params.target || "",
          filename: params.filename || "upload.bin",
          mime: params.mime || "application/octet-stream",
          base64: params.base64 || "",
        },
      ],
      "ISOLATED"
    );
  }

  if (op === "fetch") {
    const tab = await resolveTab(null, true);
    return await execInTab(tab.id, pageFetch, [
      {
        url: params.url,
        method: params.method || "GET",
        headers: params.headers || {},
        body: params.body ?? null,
        maxChars: params.max_chars || 3500,
      },
    ], "MAIN");
  }

  if (op === "go") {
    const rawTarget = String(params.target || params.url || "").trim();
    if (!rawTarget) return { ok: false, error: "Missing target URL or keyword" };
    await hydrateKeptTabs();
    const tabs = await getTabs();
    const looksLikeUrl = /^(https?:\/\/|file:\/\/)/i.test(rawTarget) || (/^[\w-]+(\.[\w-]+)+([/:?#].*)?$/.test(rawTarget) && !rawTarget.includes(" "));
    const fullUrl = looksLikeUrl ? (/^(https?:|file:)/i.test(rawTarget) ? rawTarget : "https://" + rawTarget) : null;

    let tab = null;
    let reused = false;
    let reuseReason = "";
    let needNavigate = false;
    if (fullUrl) {
      if (!params.new_tab) {
        const cTarget = canonicalUrl(fullUrl);
        const tSite = siteKey(fullUrl);
        let tPath = "";
        try { tPath = new URL(fullUrl).pathname.replace(/\/+$/, ""); } catch (_) {}
        const exact = tabs.find((t) => canonicalUrl(t.url || "") === cTarget);
        if (exact) {
          tab = exact;
          reused = true;
          reuseReason = "exact";
        } else if (tSite) {
          // Same-site intelligent reuse: protect pinned + kept tabs; prefer same pathname (+4), then homepage (+2), over deep content pages (+0); tie-break active (+1)
          let best = null;
          let bestScore = -1;
          for (const cand of tabs) {
            const curl = cand.url || "";
            if (isInternalUrl(curl) || cand.pinned || keptTabIds.has(cand.id)) continue;
            if (siteKey(curl) !== tSite) continue;
            let cpath = "";
            try { cpath = new URL(curl).pathname.replace(/\/+$/, ""); } catch (_) {}
            const score = (cpath === tPath ? 4 : (!cpath ? 2 : 0)) + (cand.active ? 1 : 0);
            if (score > bestScore) { bestScore = score; best = cand; }
          }
          if (best) {
            tab = best;
            reused = true;
            reuseReason = "same-site";
            needNavigate = true;
          }
        }
      }
    } else {
      // Keyword: token-based match over title + URL, preferring exact substring and active tab
      const tokens = rawTarget.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
      const needle = rawTarget.toLowerCase();
      let best = null;
      let bestScore = -1;
      for (const cand of tabs) {
        const hay = `${cand.title || ""} ${cand.url || ""}`.toLowerCase();
        const hits = tokens.filter((tok) => hay.includes(tok)).length;
        if (!tokens.length || hits !== tokens.length) continue;
        const score = hits * 10 + (hay.includes(needle) ? 2 : 0) + (cand.active ? 1 : 0);
        if (score > bestScore) { bestScore = score; best = cand; }
      }
      if (best) { tab = best; reused = true; reuseReason = "keyword"; }
    }

    if (tab) {
      setActiveTabId(tab.id);
      if (needNavigate) {
        const waitP = waitForTabLoad(tab.id, 20000, fullUrl);
        await chrome.tabs.update(tab.id, { url: fullUrl, active: true });
        await waitP;
        tab = await chrome.tabs.get(tab.id);
      } else {
        await chrome.tabs.update(tab.id, { active: true });
      }
      if (tab.windowId != null) {
        try { await chrome.windows.update(tab.windowId, { focused: true }); } catch (_) {}
      }
    } else if (fullUrl) {
      reused = false;
      reuseReason = "new-tab";
      tab = await chrome.tabs.create({ url: fullUrl, active: true });
      setActiveTabId(tab.id);
      await waitForTabLoad(tab.id, 20000, fullUrl);
      tab = await chrome.tabs.get(tab.id);
    } else {
      return { ok: false, error: `No open tab matching '${rawTarget}' and it is not a URL.` };
    }
    if (params.keep) markKeptTab(tab.id);

    const res = {
      ok: true,
      reused,
      reuse_reason: reuseReason,
      navigated: needNavigate || undefined,
      tab_id: tab.id,
      url: tab.url || "",
      title: tab.title || "",
    };
    if (params.snap && !isInternalUrl(tab.url || "")) {
      const snapRes = await execInTab(tab.id, pageSnap, [
        {
          detail: params.detail || "summary",
          limit: params.limit || 50,
          viewportOnly: !!params.viewport_only,
          all: !!params.all,
          hrefs: !!params.hrefs,
          match: params.match || null,
          only: params.only || null,
        },
      ]);
      if (snapRes) snapRes.tab_id = tab.id;
      res.snap = snapRes;
    }
    return res;
  }

  if (op === "run") {
    const steps = params.steps || [];
    if (!Array.isArray(steps)) return { ok: false, error: "steps must be a list" };
    let last = { ok: true };
    let completed = 0;
    for (let i = 0; i < steps.length; i++) {
      const step = steps[i];
      const stepOp = step.op;
      if (!stepOp || stepOp === "run") return { ok: false, error: `Invalid op at step ${i}: ${stepOp}` };
      const stepParams = { ...step };
      delete stepParams.op;
      last = await handleCommand(stepOp, stepParams);
      completed += 1;
      if (!last || last.ok === false) return { ok: false, failed_step: i, step, ...(last || {}) };
    }
    return { ok: true, steps_completed: completed, last };
  }

  return { ok: false, error: `Unsupported operation in extension bridge: ${op}` };
}
