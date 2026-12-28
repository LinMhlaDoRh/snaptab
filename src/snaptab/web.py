"""Native zero-browser web reader, search, and platform adapters for snaptab.

Provides built-in, low-token reading and searching across GitHub, YouTube,
Hacker News, Wikipedia, ArXiv, StackOverflow, V2EX, Reddit, and the general web
using Python stdlib (plus optional `gh` / `yt-dlp` if installed on PATH) —
requiring zero external wrappers and zero browser RAM for public content.
"""

from __future__ import annotations

import gzip
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

USER_AGENT = "snaptab/1.0.0 (+https://github.com/LinMhlaDoRh/snaptab)"

NATIVE_CHANNELS = {
    "web",
    "github",
    "youtube",
    "hn",
    "hackernews",
    "wikipedia",
    "wiki",
    "arxiv",
    "stackoverflow",
    "so",
    "v2ex",
    "reddit",
}

_ANTIBOT_PATTERNS = (
    "prove your humanity",
    "verify you are human",
    "just a moment...",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "enable javascript and cookies to continue",
    "blocked by network security",
    "g-recaptcha",
    "h-captcha",
    "cf-turnstile",
    "access denied |",
)

_VTT_TIME_RE = re.compile(
    r"^(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}[ \t]+-->[ \t]+"
    r"(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}(?:[ \t]|$)"
)
_TAG_RE = re.compile(r"<[^>]+>")


from snaptab.security import sanitize_untrusted_text


def is_antibot_text(text: str) -> bool:
    """Detect anti-bot / human-verification gates so snaptab stops cleanly."""
    low = (text or "")[:4000].lower()
    return any(p in low for p in _ANTIBOT_PATTERNS)


def _http_get_with_headers(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    data: bytes | None = None,
    method: str | None = None,
) -> tuple[int, str, str, dict[str, str]]:
    hdrs = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except Exception:
                    pass
            ct = resp.headers.get("Content-Type") or ""
            resp_hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, ct, raw.decode("utf-8", errors="replace"), resp_hdrs
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return 304, "", "", {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        raise


def _http_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    data: bytes | None = None,
    method: str | None = None,
) -> tuple[int, str, str]:
    status, ct, body, _ = _http_get_with_headers(url, headers=headers, timeout=timeout, data=data, method=method)
    return status, ct, body


class _CleanTextExtractor(HTMLParser):
    """Lightweight stdlib HTML-to-readable-text extractor."""

    _SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "nav", "footer", "aside", "header"}
    _BLOCK_TAGS = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "article", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = True
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._skip_depth == 0:
            self._chunks.append(data)

    def get_title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self.title_parts)).strip()

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        lines: list[str] = []
        prev = ""
        for ln in raw.splitlines():
            clean = re.sub(r"\s+", " ", ln).strip()
            if clean and clean != prev:
                lines.append(clean)
                prev = clean
        return "\n".join(lines)


def html_to_clean_text(raw_html: str) -> tuple[str, str]:
    parser = _CleanTextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_title(), parser.get_text()


def grep_lines(text: str, pattern: str | None, context: int = 0, max_matches: int = 25) -> str:
    """Filter text to only matching lines (+ optional context) to save tokens."""
    if not pattern:
        return text
    all_lines = text.splitlines()
    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error:
        regex = None
    needle = pattern.lower()

    hits: list[int] = []
    for idx, line in enumerate(all_lines):
        if (regex and regex.search(line)) or (not regex and needle in line.lower()):
            hits.append(idx)

    chosen: set[int] = set()
    for idx in hits[:max_matches]:
        for j in range(max(0, idx - context), min(len(all_lines), idx + context + 1)):
            chosen.add(j)

    if not chosen:
        return f"(no lines matching '{pattern}' in {len(all_lines)} lines)"
    return "\n".join(f"L{i + 1}: {all_lines[i]}" for i in sorted(chosen))


def truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n... [truncated {max_chars}/{len(text)} chars]"


def _host_matches(url: str, *domains: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return any(host == d or host.endswith("." + d) for d in domains)


def _vtt_to_text(vtt: str) -> str:
    out: list[str] = []
    in_cue = False
    block_start = True
    metadata = False
    for line in vtt.splitlines():
        s = line.strip()
        if not s:
            in_cue, block_start, metadata = False, True, False
            continue
        if block_start:
            block_start = False
            metadata = s in {"NOTE", "STYLE", "REGION"} or s.startswith(("NOTE ", "NOTE\t"))
        if metadata:
            continue
        if _VTT_TIME_RE.match(s):
            in_cue = True
            continue
        if not in_cue:
            continue
        s = html.unescape(_TAG_RE.sub("", s)).strip()
        if s and (not out or out[-1] != s):
            out.append(s)
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Platform Readers
# ---------------------------------------------------------------------------

_GH_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(?:issues|pull)/(\d+))?/?(?:[?#].*)?$"
)


def _github_api_get(path: str, accept: str = "application/vnd.github+json", timeout: float = 12.0) -> str:
    if shutil.which("gh"):
        env = dict(os.environ)
        env.update({"GH_TELEMETRY": "false", "DO_NOT_TRACK": "true", "GH_NO_UPDATE_NOTIFIER": "1"})
        proc = subprocess.run(
            ["gh", "api", "-H", f"Accept: {accept}", path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
    headers = {"Accept": accept}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    _, _, body = _http_get(f"https://api.github.com{path}", headers=headers, timeout=timeout)
    return body


def read_github(url: str) -> dict[str, Any]:
    m = _GH_RE.match(url.strip())
    if not m:
        return read_generic_web(url)
    owner, repo, num = m.groups()
    try:
        if num is None:
            info = json.loads(_github_api_get(f"/repos/{owner}/{repo}"))
            stars = info.get("stargazers_count", 0)
            lang = info.get("language") or ""
            desc = info.get("description") or ""
            readme = ""
            try:
                readme = _github_api_get(f"/repos/{owner}/{repo}/readme", accept="application/vnd.github.raw")
            except Exception:
                pass
            header = f"{owner}/{repo} | ★{stars} | {lang} | {desc}".strip(" |")
            return {
                "ok": True,
                "source": "github-native",
                "title": f"{owner}/{repo}",
                "url": info.get("html_url") or url,
                "text": f"{header}\n\n{readme}".strip(),
            }
        issue = json.loads(_github_api_get(f"/repos/{owner}/{repo}/issues/{num}"))
        comments = json.loads(_github_api_get(f"/repos/{owner}/{repo}/issues/{num}/comments?per_page=30"))
        parts = [
            f"State: {issue.get('state')} | By: @{(issue.get('user') or {}).get('login', '')}",
            issue.get("body") or "",
        ]
        for c in comments:
            parts.append(f"\n@{(c.get('user') or {}).get('login', '')}: {(c.get('body') or '').strip()}")
        return {
            "ok": True,
            "source": "github-native",
            "title": issue.get("title") or f"{owner}/{repo}#{num}",
            "url": issue.get("html_url") or url,
            "text": "\n".join(parts).strip(),
        }
    except Exception as exc:
        return {"ok": False, "source": "github-native", "error": str(exc)}


def read_youtube(url: str, subtitles: bool = False) -> dict[str, Any]:
    ytdlp = shutil.which("yt-dlp")
    if subtitles and not ytdlp:
        return {
            "ok": False,
            "source": "youtube",
            "error": "YouTube --subtitles requires `yt-dlp` on PATH (not installed). Install yt-dlp or omit --subtitles for metadata only.",
        }
    if ytdlp:
        try:
            proc = subprocess.run(
                [ytdlp, "--no-warnings", "--dump-json", "--skip-download", url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                info = json.loads(proc.stdout.strip().splitlines()[-1])
                title = info.get("title") or ""
                channel = info.get("uploader") or info.get("channel") or ""
                dur = info.get("duration_string") or info.get("duration") or ""
                views = info.get("view_count") or ""
                desc = (info.get("description") or "").strip()
                parts = [f"Channel: {channel} | Duration: {dur} | Views: {views}", "", desc]
                if subtitles:
                    with tempfile.TemporaryDirectory(prefix="snaptab-subs-") as tmp:
                        subprocess.run(
                            [
                                ytdlp, "--no-warnings", "--skip-download",
                                "--write-subs", "--write-auto-subs",
                                "--sub-langs", "en,en-orig", "--sub-format", "vtt",
                                "-o", "%(id)s.%(ext)s", url,
                            ],
                            capture_output=True,
                            timeout=25,
                            cwd=tmp,
                        )
                        vtts = sorted(Path(tmp).glob("*.vtt"))
                        if not vtts:
                            return {
                                "ok": False,
                                "source": "youtube-ytdlp",
                                "error": "No English subtitle tracks found for this YouTube video.",
                            }
                        sub_text = _vtt_to_text(vtts[0].read_text(encoding="utf-8", errors="replace"))
                        parts.extend(["", "--- Transcript ---", sub_text])
                return {
                    "ok": True,
                    "source": "youtube-ytdlp",
                    "title": title,
                    "url": info.get("webpage_url") or url,
                    "text": "\n".join(parts).strip(),
                }
            if subtitles:
                err_msg = (proc.stderr or "").strip() or f"yt-dlp exited with code {proc.returncode}"
                return {"ok": False, "source": "youtube-ytdlp", "error": err_msg}
        except Exception as exc:
            if subtitles:
                return {"ok": False, "source": "youtube-ytdlp", "error": str(exc)}

    # Zero-dependency oEmbed fallback
    try:
        oembed = f"https://www.youtube.com/oembed?url={urllib.parse.quote(url, safe='')}&format=json"
        _, _, body = _http_get(oembed, timeout=10.0)
        data = json.loads(body)
        return {
            "ok": True,
            "source": "youtube-oembed",
            "title": data.get("title") or "",
            "url": url,
            "text": f"Channel: {data.get('author_name', '')} ({data.get('author_url', '')})",
        }
    except Exception as exc:
        return {"ok": False, "source": "youtube", "error": str(exc)}


def read_hackernews(url: str) -> dict[str, Any]:
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    item_id = (qs.get("id") or [None])[0]
    if not item_id or not item_id.isdigit():
        return read_generic_web(url)
    try:
        _, _, body = _http_get(f"https://hn.algolia.com/api/v1/items/{item_id}", timeout=12.0)
        data = json.loads(body)
        title = data.get("title") or f"HN #{item_id}"
        lines = [
            f"Points: {data.get('points', 0)} | By: {data.get('author', '')} | Link: {data.get('url') or url}",
        ]
        if data.get("text"):
            _, clean_body = html_to_clean_text(data["text"])
            lines.append(clean_body)
        for child in (data.get("children") or [])[:15]:
            if child.get("text"):
                _, ctext = html_to_clean_text(child["text"])
                lines.append(f"\n@{child.get('author', '')}: {ctext[:500]}")
        return {"ok": True, "source": "hn-native", "title": title, "url": url, "text": "\n".join(lines).strip()}
    except Exception as exc:
        return {"ok": False, "source": "hn-native", "error": str(exc)}


def read_wikipedia(url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if "/wiki/" not in parsed.path:
        return read_generic_web(url)
    slug = parsed.path.split("/wiki/", 1)[1]
    lang = (parsed.hostname or "en.wikipedia.org").split(".")[0]
    try:
        api = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{slug}"
        _, _, body = _http_get(api, timeout=10.0)
        data = json.loads(body)
        return {
            "ok": True,
            "source": "wikipedia-native",
            "title": data.get("title") or slug,
            "url": (data.get("content_urls") or {}).get("desktop", {}).get("page") or url,
            "text": f"{data.get('description', '')}\n\n{data.get('extract', '')}".strip(),
        }
    except Exception as exc:
        return {"ok": False, "source": "wikipedia-native", "error": str(exc)}


def read_arxiv(url: str) -> dict[str, Any]:
    m = re.search(r"arxiv\.org/(?:abs|pdf)/([0-9]+\.[0-9]+(?:v\d+)?)", url)
    if not m:
        return read_generic_web(url)
    aid = m.group(1)
    try:
        _, _, xml_body = _http_get(f"https://export.arxiv.org/api/query?id_list={aid}", timeout=12.0)
        root = ET.fromstring(xml_body)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entry = root.find("a:entry", ns)
        if entry is None:
            return {"ok": False, "source": "arxiv-native", "error": f"Paper {aid} not found"}
        title = re.sub(r"\s+", " ", (entry.findtext("a:title", "", ns) or "")).strip()
        summary = re.sub(r"\s+", " ", (entry.findtext("a:summary", "", ns) or "")).strip()
        authors = [a.findtext("a:name", "", ns) for a in entry.findall("a:author", ns)]
        published = (entry.findtext("a:published", "", ns) or "")[:10]
        return {
            "ok": True,
            "source": "arxiv-native",
            "title": title,
            "url": f"https://arxiv.org/abs/{aid}",
            "text": f"Authors: {', '.join(authors[:8])} | Published: {published}\n\n{summary}",
        }
    except Exception as exc:
        return {"ok": False, "source": "arxiv-native", "error": str(exc)}


def read_stackoverflow(url: str) -> dict[str, Any]:
    m = re.search(r"stackoverflow\.com/questions/(\d+)", url)
    if not m:
        return read_generic_web(url)
    qid = m.group(1)
    try:
        q_api = f"https://api.stackexchange.com/2.3/questions/{qid}?site=stackoverflow&filter=withbody"
        _, _, q_raw = _http_get(q_api, timeout=12.0)
        q_items = json.loads(q_raw).get("items") or []
        if not q_items:
            return {"ok": False, "source": "so-native", "error": f"Question {qid} not found"}
        q = q_items[0]
        _, q_body = html_to_clean_text(q.get("body") or "")
        lines = [f"Score: {q.get('score', 0)} | Tags: {', '.join(q.get('tags') or [])}", "", q_body]

        a_api = f"https://api.stackexchange.com/2.3/questions/{qid}/answers?order=desc&sort=votes&site=stackoverflow&filter=withbody&pagesize=3"
        _, _, a_raw = _http_get(a_api, timeout=12.0)
        for idx, ans in enumerate(json.loads(a_raw).get("items") or [], 1):
            _, a_body = html_to_clean_text(ans.get("body") or "")
            acc = " [ACCEPTED]" if ans.get("is_accepted") else ""
            lines.append(f"\n--- Answer #{idx} (score={ans.get('score', 0)}{acc}) ---\n{a_body}")
        return {
            "ok": True,
            "source": "so-native",
            "title": html.unescape(q.get("title") or f"SO #{qid}"),
            "url": q.get("link") or url,
            "text": "\n".join(lines).strip(),
        }
    except Exception as exc:
        return {"ok": False, "source": "so-native", "error": str(exc)}


def read_v2ex(url: str) -> dict[str, Any]:
    m = re.search(r"v2ex\.com/t/(\d+)", url)
    if not m:
        return read_generic_web(url)
    tid = m.group(1)
    try:
        _, _, raw = _http_get(f"https://www.v2ex.com/api/topics/show.json?id={tid}", timeout=10.0)
        items = json.loads(raw)
        if not items:
            return {"ok": False, "source": "v2ex-native", "error": f"Topic {tid} not found"}
        t = items[0]
        return {
            "ok": True,
            "source": "v2ex-native",
            "title": t.get("title") or f"V2EX #{tid}",
            "url": t.get("url") or url,
            "text": f"By: {(t.get('member') or {}).get('username', '')} | Replies: {t.get('replies', 0)}\n\n{t.get('content', '')}".strip(),
        }
    except Exception as exc:
        return {"ok": False, "source": "v2ex-native", "error": str(exc)}


def read_reddit(url: str) -> dict[str, Any]:
    clean_url = url.split("?", 1)[0].rstrip("/")
    json_url = clean_url if clean_url.endswith(".json") else clean_url + ".json"
    try:
        _, ct, body = _http_get(json_url, headers={"Accept": "application/json"}, timeout=12.0)
        if is_antibot_text(body) or "text/html" in ct.lower():
            return {
                "ok": False,
                "blocked": True,
                "source": "reddit-native",
                "error": "Reddit returned a network-security or verification gate. Open it in your logged-in Chrome/Edge/Brave tab and use `snaptab --attach`.",
            }
        data = json.loads(body)
        if isinstance(data, list) and data:
            post = data[0]["data"]["children"][0]["data"]
            lines = [
                f"r/{post.get('subreddit', '')} | u/{post.get('author', '')} | Score: {post.get('score', 0)} | Comments: {post.get('num_comments', 0)}",
                post.get("selftext") or post.get("url") or "",
            ]
            if len(data) > 1:
                for c in (data[1]["data"].get("children") or [])[:15]:
                    cd = c.get("data") or {}
                    if cd.get("body"):
                        lines.append(f"\nu/{cd.get('author', '')} ({cd.get('score', 0)}): {cd['body'][:500]}")
            return {
                "ok": True,
                "source": "reddit-native",
                "title": post.get("title") or url,
                "url": url,
                "text": "\n".join(lines).strip(),
            }
        return {"ok": False, "source": "reddit-native", "error": "Unexpected Reddit JSON payload"}
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 429):
            return {
                "ok": False,
                "blocked": True,
                "source": "reddit-native",
                "error": f"Reddit returned HTTP {exc.code}. Open it in your logged-in browser tab and use `snaptab --attach`.",
            }
        return {"ok": False, "source": "reddit-native", "error": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "source": "reddit-native", "error": str(exc)}


def _read_via_jina(url: str, timeout: float = 12.0) -> dict[str, Any] | None:
    try:
        _, _, body = _http_get(
            f"https://r.jina.ai/{url}",
            headers={"Accept": "text/plain", "X-Return-Format": "text"},
            timeout=timeout,
        )
        if not body.strip() or is_antibot_text(body):
            return None
        title = ""
        lines = body.splitlines()
        if lines and lines[0].startswith("Title:"):
            title = lines[0].split(":", 1)[1].strip()
        return {"ok": True, "source": "jina-reader", "title": title or url, "url": url, "text": body.strip()}
    except Exception:
        return None


_JSONLD_OPEN_RE = re.compile(
    r'<script\b[^>]*\btype\s*=\s*["\']application/ld\+json["\'][^>]*>',
    re.I,
)
_NEXT_DATA_OPEN_RE = re.compile(
    r'<script\b[^>]*\bid\s*=\s*["\']__NEXT_DATA__["\'][^>]*>',
    re.I,
)
_STATE_ASSIGN_RE = re.compile(
    r'window\.(__NUXT__|__APOLLO_STATE__|__PRELOADED_STATE__|__INITIAL_STATE__)\s*=\s*\{',
)
_MAX_HYDRATION_BYTES = 8 * 1024 * 1024


def _compact_json_summary(obj: Any, max_chars: int = 2500) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return raw if len(raw) <= max_chars else raw[:max_chars] + "..."


def _extract_balanced_json_object(src: str, open_brace_idx: int, max_len: int = 512_000) -> str | None:
    """Linear O(n) balanced-brace JSON object extractor with zero regex backtracking."""
    n = min(len(src), open_brace_idx + max_len)
    if open_brace_idx < 0 or open_brace_idx >= n or src[open_brace_idx] != "{":
        return None
    depth = 0
    in_str = False
    escape = False
    for i in range(open_brace_idx, n):
        ch = src[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[open_brace_idx : i + 1]
    return None


def _extract_next_data_fast(raw_html: str) -> dict[str, Any] | None:
    """Sub-millisecond byte-level __NEXT_DATA__ slicer (no dot-all regex backtracking)."""
    if len(raw_html) > _MAX_HYDRATION_BYTES or "__NEXT_DATA__" not in raw_html:
        return None
    m_open = _NEXT_DATA_OPEN_RE.search(raw_html)
    if not m_open:
        return None
    start = m_open.end()
    end = raw_html.find("</script>", start)
    if end == -1:
        end = raw_html.lower().find("</script>", start)
    if end == -1:
        return None
    try:
        data = json.loads(raw_html[start:end].strip())
        page_props = (data.get("props") or {}).get("pageProps")
        build_id = str(data.get("buildId") or "")
        payload = page_props if page_props is not None else data
        title = ""
        if isinstance(payload, dict):
            title = str(payload.get("title") or payload.get("name") or "")
        hdr = f"[__NEXT_DATA__ buildId={build_id}]" if build_id else "[__NEXT_DATA__]"
        return {
            "kind": "next-data",
            "title": title,
            "build_id": build_id,
            "text": f"{hdr}\n{_compact_json_summary(payload)}",
        }
    except Exception:
        return None


def _extract_rsc_flight(raw_html: str) -> dict[str, Any] | None:
    """Linear Next.js App Router self.__next_f.push([1, '...']) RSC Flight chunk assembler."""
    if len(raw_html) > _MAX_HYDRATION_BYTES or "self.__next_f.push(" not in raw_html:
        return None
    marker = "self.__next_f.push("
    pos = 0
    chunks: list[str] = []
    n = len(raw_html)
    while True:
        idx = raw_html.find(marker, pos)
        if idx == -1:
            break
        cur = idx + len(marker)
        # Expect `[1,"..."]` (allow whitespace)
        while cur < n and raw_html[cur] in " \t\r\n":
            cur += 1
        if cur >= n or raw_html[cur] != "[":
            pos = cur
            continue
        cur += 1
        while cur < n and raw_html[cur] in " \t\r\n":
            cur += 1
        if cur >= n or raw_html[cur] != "1":
            pos = cur
            continue
        cur += 1
        while cur < n and raw_html[cur] in " \t\r\n,":
            cur += 1
        if cur >= n or raw_html[cur] != '"':
            pos = cur
            continue
        # Linear scan for closing unescaped quote
        str_start = cur
        cur += 1
        esc = False
        while cur < n:
            ch = raw_html[cur]
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                break
            cur += 1
        if cur < n and raw_html[cur] == '"':
            try:
                decoded = json.loads(raw_html[str_start : cur + 1])
                if isinstance(decoded, str):
                    chunks.append(decoded)
            except Exception:
                pass
        pos = cur + 1

    if not chunks:
        return None

    flight_stream = "".join(chunks)
    records: dict[str, Any] = {}
    extracted_strings: list[str] = []
    title = ""

    for line in flight_stream.splitlines():
        if ":" not in line:
            continue
        cid, rest = line.split(":", 1)
        cid = cid.strip()
        rest = rest.strip()
        if not rest:
            continue
        # Skip client module import records (I[...]) and hint records (HL/H)
        if rest[0] in ("I", "H", "E") and (len(rest) == 1 or rest[1] in ("[", "{", '"')):
            continue
        payload_str = rest[1:] if rest[0] in ("T", "S") and len(rest) > 1 and rest[1] in ('"', "{", "[") else rest
        try:
            val = json.loads(payload_str)
            records[cid] = val
        except Exception:
            if len(rest) >= 12:
                records[cid] = rest

    def _collect_text(obj: Any, depth: int = 0) -> None:
        nonlocal title
        if depth > 14 or len(extracted_strings) >= 120:
            return
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith(("$L", "$@", "$F", "$S")) or len(s) < 3:
                return
            if s.startswith("$") and len(s) <= 8:
                ref_id = s[1:]
                if ref_id in records and depth < 10:
                    _collect_text(records[ref_id], depth + 1)
                return
            if not s.startswith(("http://", "https://", "/_next/")) and s not in extracted_strings:
                extracted_strings.append(s)
        elif isinstance(obj, list):
            # React element tuple: ["$", tag, key, props]
            if len(obj) >= 4 and obj[0] == "$" and isinstance(obj[1], str) and isinstance(obj[3], dict):
                tag = obj[1].lower()
                props = obj[3]
                if tag == "title" and not title and isinstance(props.get("children"), str):
                    title = props["children"].strip()
                if tag not in ("script", "style", "meta", "link"):
                    _collect_text(props.get("children"), depth + 1)
                return
            for item in obj:
                _collect_text(item, depth + 1)
        elif isinstance(obj, dict):
            for k in ("title", "name", "headline", "description", "body", "content", "price", "children"):
                if k in obj:
                    if k in ("title", "headline") and not title and isinstance(obj[k], str):
                        title = obj[k].strip()
                    _collect_text(obj[k], depth + 1)

    for rec in records.values():
        _collect_text(rec)

    if not extracted_strings and not records:
        return None

    summary = "\n".join(extracted_strings[:60]) if extracted_strings else _compact_json_summary(records)
    return {
        "kind": "rsc-flight",
        "title": title,
        "chunks": len(chunks),
        "text": f"[RSC_FLIGHT chunks={len(chunks)}]\n{summary[:2500]}",
    }


def extract_ssr_and_jsonld(raw_html: str) -> dict[str, Any] | None:
    """Tier-0 cascade: __NEXT_DATA__ (byte slicer) -> self.__next_f (RSC Flight) -> window.__STATE__ -> JSON-LD."""
    next_res = _extract_next_data_fast(raw_html)
    if next_res:
        return next_res

    rsc_res = _extract_rsc_flight(raw_html)
    if rsc_res:
        return rsc_res

    m_state = _STATE_ASSIGN_RE.search(raw_html)
    if m_state:
        kind_raw = m_state.group(1)
        blob = _extract_balanced_json_object(raw_html, m_state.end() - 1)
        if blob:
            try:
                data = json.loads(blob)
                kind = kind_raw.strip("_").lower().replace("_", "-")
                return {
                    "kind": kind,
                    "title": "",
                    "text": f"[{kind_raw}]\n{_compact_json_summary(data)}",
                }
            except Exception:
                pass

    jsonld_items: list[Any] = []
    pos = 0
    while True:
        m_ld = _JSONLD_OPEN_RE.search(raw_html, pos)
        if not m_ld:
            break
        start = m_ld.end()
        end = raw_html.find("</script>", start)
        if end == -1:
            break
        pos = end + 9
        try:
            parsed = json.loads(raw_html[start:end].strip())
            if isinstance(parsed, dict):
                parsed = {k: v for k, v in parsed.items() if k != "@context"}
            jsonld_items.append(parsed)
        except Exception:
            continue
    if jsonld_items:
        first = jsonld_items[0] if isinstance(jsonld_items[0], dict) else {}
        title = str(first.get("headline") or first.get("name") or "")
        return {
            "kind": "json-ld",
            "title": title,
            "text": "[JSON-LD]\n" + _compact_json_summary(jsonld_items[0] if len(jsonld_items) == 1 else jsonld_items),
        }
    return None


def read_generic_web(url: str) -> dict[str, Any]:
    from snaptab.cache import get_http_validators, store_http_validators

    cache_key = f"http:{url}"
    validators = get_http_validators(cache_key)
    req_headers: dict[str, str] = {"Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8"}
    if validators:
        if validators.get("etag"):
            req_headers["If-None-Match"] = validators["etag"]
        if validators.get("last_modified"):
            req_headers["If-Modified-Since"] = validators["last_modified"]

    # 1. Fast direct HTTP fetch + 304 conditional cache + SSR/JSON-LD + stdlib clean text
    http_err_detail: str | None = None
    try:
        status, ct, body, resp_hdrs = _http_get_with_headers(url, headers=req_headers, timeout=12.0)
        if status == 304 and validators:
            return {
                "ok": True,
                "not_modified": True,
                "source": "http-304-cache",
                "title": validators.get("title") or url,
                "url": url,
                "text": validators.get("text", ""),
            }
        if is_antibot_text(body):
            return {
                "ok": False,
                "blocked": True,
                "source": "http-native",
                "error": "Site returned a human-verification / anti-bot challenge. Complete it in your visible browser tab first.",
            }
        etag = resp_hdrs.get("etag", "")
        last_mod = resp_hdrs.get("last-modified", "")
        if "text/plain" in ct.lower() or "application/json" in ct.lower():
            clean_txt, idpi = sanitize_untrusted_text(body.strip())
            store_http_validators(cache_key, clean_txt, etag=etag, last_modified=last_mod, meta={"title": url, "url": url, "source": "http-native"})
            res: dict[str, Any] = {"ok": True, "source": "http-native", "title": url, "url": url, "text": clean_txt}
            if idpi:
                res["idpi_sanitized"] = True
            return res

        title, text = html_to_clean_text(body)
        ssr = extract_ssr_and_jsonld(body)
        if ssr and len(text) < 120:
            clean_txt, idpi = sanitize_untrusted_text(ssr["text"])
            out_title = title or ssr.get("title") or url
            src = f"ssr-{ssr['kind']}"
            store_http_validators(cache_key, clean_txt, etag=etag, last_modified=last_mod, meta={"title": out_title, "url": url, "source": src})
            res = {"ok": True, "source": src, "title": out_title, "url": url, "text": clean_txt}
            if idpi:
                res["idpi_sanitized"] = True
            return res
        if text:
            combined = f"{text}\n\n{ssr['text']}" if (ssr and ssr["kind"] == "json-ld" and len(text) < 2000) else text
            clean_txt, idpi = sanitize_untrusted_text(combined)
            store_http_validators(cache_key, clean_txt, etag=etag, last_modified=last_mod, meta={"title": title or url, "url": url, "source": "http-native"})
            res = {"ok": True, "source": "http-native", "title": title or url, "url": url, "text": clean_txt}
            if idpi:
                res["idpi_sanitized"] = True
            return res
    except urllib.error.HTTPError as exc:
        http_err_detail = f"HTTP {exc.code}"
    except Exception as exc:
        http_err_detail = str(exc)

    # 2. Jina Reader fallback (handles JS-rendered public articles with 0 local RAM)
    jina = _read_via_jina(url)
    if jina:
        return jina

    err_suffix = f" (direct HTTP failed: {http_err_detail})" if http_err_detail else ""
    return {
        "ok": False,
        "need_browser": True,
        "source": "web-native",
        "error": f"Could not extract clean text via HTTP/Reader{err_suffix}.",
    }


def read_url_native(url: str, *, subtitles: bool = False) -> dict[str, Any]:
    """Dispatch any URL to its fastest native zero-browser reader."""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    if _host_matches(url, "github.com"):
        return read_github(url)
    if _host_matches(url, "youtube.com", "youtu.be"):
        return read_youtube(url, subtitles=subtitles)
    if _host_matches(url, "news.ycombinator.com"):
        return read_hackernews(url)
    if _host_matches(url, "wikipedia.org"):
        return read_wikipedia(url)
    if _host_matches(url, "arxiv.org"):
        return read_arxiv(url)
    if _host_matches(url, "stackoverflow.com"):
        return read_stackoverflow(url)
    if _host_matches(url, "v2ex.com"):
        return read_v2ex(url)
    if _host_matches(url, "reddit.com"):
        return read_reddit(url)
    return read_generic_web(url)


# ---------------------------------------------------------------------------
# Native Zero-Key Search (Exa free MCP + DuckDuckGo + Platform APIs)
# ---------------------------------------------------------------------------

def _search_exa_free(query: str, limit: int = 5, timeout: float = 15.0) -> list[dict[str, str]] | None:
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "web_search_exa", "arguments": {"query": query, "numResults": limit}},
    }).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    exa_key = os.environ.get("EXA_API_KEY", "").strip()
    if exa_key:
        hdrs["x-api-key"] = exa_key
    try:
        _, _, body = _http_get(
            "https://mcp.exa.ai/mcp",
            headers=hdrs,
            data=payload,
            timeout=timeout,
        )
        # Parse either direct JSON or SSE `data: {...}`
        parsed: dict[str, Any] | None = None
        for line in body.splitlines():
            s = line.strip()
            if s.startswith("data:"):
                s = s[5:].strip()
            if s.startswith("{"):
                try:
                    parsed = json.loads(s)
                    if "result" in parsed:
                        break
                except Exception:
                    continue
        if not parsed or "result" not in parsed:
            return None
        if parsed["result"].get("isError"):
            return None
        content = parsed["result"].get("content") or []
        text_blob = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
        if not text_blob.strip():
            return None
        items: list[dict[str, str]] = []
        blocks = re.split(r"\n(?=Title:\s)", text_blob.strip())
        for blk in blocks[:limit]:
            t_m = re.search(r"^Title:\s*(.+)$", blk, re.M)
            u_m = re.search(r"^URL:\s*(.+)$", blk, re.M)
            txt_m = re.search(r"^Text:\s*(.+)", blk, re.M | re.S)
            if t_m or u_m:
                items.append({
                    "title": (t_m.group(1) if t_m else "").strip(),
                    "url": (u_m.group(1) if u_m else "").strip(),
                    "snippet": re.sub(r"\s+", " ", (txt_m.group(1) if txt_m else "")).strip()[:220],
                })
        return items if items else None
    except Exception:
        return None


def _search_ddg_html(query: str, limit: int = 5, timeout: float = 12.0) -> list[dict[str, str]]:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    _, _, body = _http_get(url, headers={"Accept": "text/html"}, timeout=timeout)
    if is_antibot_text(body) or "anomaly-modal" in body.lower():
        raise RuntimeError("DuckDuckGo returned an anti-bot / human-verification challenge.")
    items: list[dict[str, str]] = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S):
        href = html.unescape(m.group(1))
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = (qs.get("uddg") or [href])[0]
        title = re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub("", m.group(2)))).strip()
        if title and href:
            items.append({"title": title, "url": href, "snippet": ""})
        if len(items) >= limit:
            break
    return items


def _search_brave_api(query: str, limit: int = 5, timeout: float = 10.0) -> list[dict[str, str]]:
    api_key = os.environ.get("BRAVE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("BRAVE_API_KEY not set")
    url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode({"q": query, "count": limit})
    _, _, body = _http_get(url, headers={"Accept": "application/json", "X-Subscription-Token": api_key}, timeout=timeout)
    data = json.loads(body)
    out: list[dict[str, str]] = []
    for r in ((data.get("web") or {}).get("results") or [])[:limit]:
        out.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("url") or "").strip(),
            "snippet": str(r.get("description") or "").strip()[:220],
            "engine": "brave-api",
        })
    return out


def _search_tavily_api(query: str, limit: int = 5, timeout: float = 12.0) -> list[dict[str, str]]:
    api_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY not set")
    payload = json.dumps({"api_key": api_key, "query": query, "max_results": limit}).encode("utf-8")
    _, _, body = _http_get("https://api.tavily.com/search", headers={"Content-Type": "application/json"}, data=payload, timeout=timeout)
    data = json.loads(body)
    out: list[dict[str, str]] = []
    for r in (data.get("results") or [])[:limit]:
        out.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("url") or "").strip(),
            "snippet": str(r.get("content") or "").strip()[:220],
            "engine": "tavily-api",
        })
    return out


def _search_serper_api(query: str, limit: int = 5, timeout: float = 10.0) -> list[dict[str, str]]:
    api_key = os.environ.get("SERPER_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("SERPER_API_KEY not set")
    payload = json.dumps({"q": query, "num": limit}).encode("utf-8")
    _, _, body = _http_get(
        "https://google.serper.dev/search",
        headers={"Content-Type": "application/json", "X-API-KEY": api_key},
        data=payload,
        timeout=timeout,
    )
    data = json.loads(body)
    out: list[dict[str, str]] = []
    for r in (data.get("organic") or [])[:limit]:
        out.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("link") or "").strip(),
            "snippet": str(r.get("snippet") or "").strip()[:220],
            "engine": "serper-api",
        })
    return out


def _search_searxng(query: str, limit: int = 5, timeout: float = 10.0) -> list[dict[str, str]]:
    base = os.environ.get("SNAPTAB_SEARXNG_URL", "").strip().rstrip("/")
    if not base:
        raise RuntimeError("SNAPTAB_SEARXNG_URL not set")
    url = f"{base}/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    _, _, body = _http_get(url, headers={"Accept": "application/json"}, timeout=timeout)
    data = json.loads(body)
    out: list[dict[str, str]] = []
    for r in (data.get("results") or [])[:limit]:
        out.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("url") or "").strip(),
            "snippet": str(r.get("content") or "").strip()[:220],
            "engine": str(r.get("engine") or "searxng"),
        })
    return out


def _search_ddg_lite(query: str, limit: int = 5, timeout: float = 10.0) -> list[dict[str, str]]:
    url = "https://lite.duckduckgo.com/lite/?" + urllib.parse.urlencode({"q": query})
    _, _, body = _http_get(url, headers={"Accept": "text/html"}, timeout=timeout)
    if is_antibot_text(body) or "anomaly-modal" in body.lower():
        raise RuntimeError("DDG Lite returned an anti-bot challenge.")
    items: list[dict[str, str]] = []
    for m in re.finditer(r'<a[^>]+class=["\']result-link["\'][^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', body, re.I | re.S):
        href = html.unescape(m.group(1))
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = (qs.get("uddg") or [href])[0]
        title = re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub("", m.group(2)))).strip()
        if title and href:
            items.append({"title": title, "url": href, "snippet": "", "engine": "ddg-lite"})
        if len(items) >= limit:
            break
    return items


def _search_mojeek(query: str, limit: int = 5, timeout: float = 10.0) -> list[dict[str, str]]:
    url = "https://www.mojeek.com/search?" + urllib.parse.urlencode({"q": query})
    _, _, body = _http_get(url, headers={"Accept": "text/html"}, timeout=timeout)
    if is_antibot_text(body):
        raise RuntimeError("Mojeek returned an anti-bot challenge.")
    items: list[dict[str, str]] = []
    for m in re.finditer(r'<a[^>]+class=["\']title["\'][^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', body, re.I | re.S):
        href = html.unescape(m.group(1)).strip()
        title = re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub("", m.group(2)))).strip()
        if title and href.startswith(("http://", "https://")):
            items.append({"title": title, "url": href, "snippet": "", "engine": "mojeek"})
        if len(items) >= limit:
            break
    return items


def _search_wikipedia_fallback(query: str, limit: int = 5, timeout: float = 8.0) -> list[dict[str, str]]:
    _, _, raw = _http_get(
        "https://en.wikipedia.org/w/api.php?"
        + urllib.parse.urlencode({"action": "opensearch", "search": query, "limit": limit, "format": "json"}),
        timeout=timeout,
    )
    arr = json.loads(raw)
    titles, descs, urls = (arr[1], arr[2], arr[3]) if len(arr) >= 4 else ([], [], [])
    return [
        {"title": t, "url": u, "snippet": d[:200], "engine": "wikipedia"}
        for t, d, u in zip(titles, descs, urls)
        if t and u
    ]


def _search_web_resilient(query: str, channel: str, limit: int = 5) -> dict[str, Any]:
    """3-Tier resilient search router: Commercial APIs -> Local SearXNG -> Parallel Keyless Metasearch."""
    import concurrent.futures

    unresponsive: list[list[str]] = []

    # Tier 1: Commercial API circuit breaker (only invoked when user sets an API key)
    tier1_providers: list[tuple[str, str, Any]] = [
        ("brave-api", "BRAVE_API_KEY", _search_brave_api),
        ("tavily-api", "TAVILY_API_KEY", _search_tavily_api),
        ("serper-api", "SERPER_API_KEY", _search_serper_api),
    ]
    for eng, env_key, fn in tier1_providers:
        if os.environ.get(env_key, "").strip():
            try:
                items = fn(query, limit=limit)
                if items:
                    return {
                        "ok": True,
                        "source": eng,
                        "channel": channel,
                        "query": query,
                        "items": items[:limit],
                        "unresponsive_engines": unresponsive,
                    }
            except Exception as exc:
                unresponsive.append([eng, str(exc)])

    if os.environ.get("EXA_API_KEY", "").strip():
        exa_items = _search_exa_free(query, limit=limit)
        if exa_items:
            for it in exa_items:
                it.setdefault("engine", "exa-api")
            return {
                "ok": True,
                "source": "exa-api",
                "channel": channel,
                "query": query,
                "items": exa_items[:limit],
                "unresponsive_engines": unresponsive,
            }
        unresponsive.append(["exa-api", "empty or error"])

    # Tier 2: Optional external local SearXNG service (AGPL-isolated)
    if os.environ.get("SNAPTAB_SEARXNG_URL", "").strip():
        try:
            sx_items = _search_searxng(query, limit=limit)
            if sx_items:
                return {
                    "ok": True,
                    "source": "searxng",
                    "channel": channel,
                    "query": query,
                    "items": sx_items[:limit],
                    "unresponsive_engines": unresponsive,
                }
            unresponsive.append(["searxng", "0 results"])
        except Exception as exc:
            unresponsive.append(["searxng", str(exc)])

    # Tier 3: Parallel keyless metasearch with deduplication and per-engine fault tolerance
    def _run_exa() -> list[dict[str, str]]:
        res = _search_exa_free(query, limit=limit, timeout=8.0)
        if not res:
            raise RuntimeError("rate-limited or empty")
        for it in res:
            it.setdefault("engine", "exa-free")
        return res

    engines: list[tuple[str, Any]] = [
        ("exa-free", _run_exa),
        ("ddg-html", lambda: [{**it, "engine": "ddg-html"} for it in _search_ddg_html(query, limit=limit, timeout=8.0)]),
        ("ddg-lite", lambda: _search_ddg_lite(query, limit=limit, timeout=8.0)),
        ("mojeek", lambda: _search_mojeek(query, limit=limit, timeout=8.0)),
        ("wikipedia", lambda: _search_wikipedia_fallback(query, limit=limit, timeout=8.0)),
    ]

    merged: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    used_engines: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(engines)) as pool:
        futs = {pool.submit(fn): name for name, fn in engines}
        by_engine: dict[str, list[dict[str, str]]] = {}
        for fut in concurrent.futures.as_completed(futs, timeout=12.0):
            name = futs[fut]
            try:
                res_items = fut.result()
                if res_items:
                    by_engine[name] = res_items
                else:
                    unresponsive.append([name, "0 results"])
            except Exception as exc:
                unresponsive.append([name, str(exc)])

    # Merge in priority order so general web engines rank ahead of encyclopedia fallback
    for name, _ in engines:
        for it in by_engine.get(name, []):
            u = it.get("url", "").strip().rstrip("/")
            if not u or u in seen_urls:
                continue
            seen_urls.add(u)
            merged.append(it)
            if name not in used_engines:
                used_engines.append(name)
            if len(merged) >= limit:
                break
        if len(merged) >= limit:
            break

    if not merged:
        return {
            "ok": False,
            "source": "metasearch",
            "channel": channel,
            "query": query,
            "unresponsive_engines": unresponsive,
            "error": f"All search providers failed ({', '.join(f'{e}: {r}' for e, r in unresponsive[:4])})",
        }

    return {
        "ok": True,
        "source": f"metasearch:{'+'.join(used_engines)}",
        "channel": channel,
        "query": query,
        "items": merged[:limit],
        "unresponsive_engines": unresponsive,
    }


def search_native(channel: str, query: str, limit: int = 5) -> dict[str, Any]:
    ch = channel.lower().strip()
    try:
        if ch == "github":
            raw = _github_api_get("/search/repositories?" + urllib.parse.urlencode({"q": query, "per_page": limit}))
            data = json.loads(raw)
            items = [
                {
                    "title": f"{r.get('full_name')} (★{r.get('stargazers_count', 0)})",
                    "url": r.get("html_url", ""),
                    "snippet": (r.get("description") or "")[:180],
                }
                for r in (data.get("items") or [])[:limit]
            ]
            return {"ok": True, "source": "github-native", "channel": "github", "items": items}

        if ch in ("hn", "hackernews"):
            _, _, raw = _http_get(
                "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": query, "hitsPerPage": limit})
            )
            hits = json.loads(raw).get("hits") or []
            items = [
                {
                    "title": f"{h.get('title') or h.get('story_title') or ''} ({h.get('points', 0)} pts)",
                    "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID', '')}",
                    "snippet": f"by {h.get('author', '')} | comments={h.get('num_comments', 0)}",
                }
                for h in hits[:limit]
            ]
            return {"ok": True, "source": "hn-native", "channel": "hn", "items": items}

        if ch in ("wiki", "wikipedia"):
            _, _, raw = _http_get(
                "https://en.wikipedia.org/w/api.php?"
                + urllib.parse.urlencode({"action": "opensearch", "search": query, "limit": limit, "format": "json"})
            )
            arr = json.loads(raw)
            titles, descs, urls = (arr[1], arr[2], arr[3]) if len(arr) >= 4 else ([], [], [])
            items = [
                {"title": t, "url": u, "snippet": d[:180]}
                for t, d, u in zip(titles, descs, urls)
            ]
            return {"ok": True, "source": "wikipedia-native", "channel": "wikipedia", "items": items}

        if ch == "arxiv":
            _, _, xml_body = _http_get(
                "https://export.arxiv.org/api/query?"
                + urllib.parse.urlencode({"search_query": f"all:{query}", "start": 0, "max_results": limit})
            )
            root = ET.fromstring(xml_body)
            ns = {"a": "http://www.w3.org/2005/Atom"}
            items = []
            for entry in root.findall("a:entry", ns)[:limit]:
                items.append({
                    "title": re.sub(r"\s+", " ", (entry.findtext("a:title", "", ns) or "")).strip(),
                    "url": (entry.findtext("a:id", "", ns) or "").strip(),
                    "snippet": re.sub(r"\s+", " ", (entry.findtext("a:summary", "", ns) or "")).strip()[:180],
                })
            return {"ok": True, "source": "arxiv-native", "channel": "arxiv", "items": items}

        if ch in ("so", "stackoverflow"):
            _, _, raw = _http_get(
                "https://api.stackexchange.com/2.3/search/advanced?"
                + urllib.parse.urlencode({"q": query, "site": "stackoverflow", "pagesize": limit, "sort": "relevance"})
            )
            items = [
                {
                    "title": f"{html.unescape(q.get('title', ''))} (score={q.get('score', 0)})",
                    "url": q.get("link", ""),
                    "snippet": f"answers={q.get('answer_count', 0)} | tags={','.join((q.get('tags') or [])[:4])}",
                }
                for q in (json.loads(raw).get("items") or [])[:limit]
            ]
            return {"ok": True, "source": "so-native", "channel": "stackoverflow", "items": items}

        if ch == "youtube" and shutil.which("yt-dlp"):
            proc = subprocess.run(
                [shutil.which("yt-dlp") or "yt-dlp", "--no-warnings", "--flat-playlist", "--dump-json", f"ytsearch{limit}:{query}"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            items = []
            for ln in proc.stdout.splitlines():
                if not ln.strip():
                    continue
                info = json.loads(ln)
                vid = info.get("id", "")
                items.append({
                    "title": info.get("title") or "",
                    "url": info.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else ""),
                    "snippet": f"by {info.get('channel') or info.get('uploader') or ''}",
                })
            return {"ok": True, "source": "youtube-ytdlp", "channel": "youtube", "items": items}

        # General web search (or site-scoped search for reddit, etc.)
        effective_query = f"site:reddit.com {query}" if ch == "reddit" else query
        return _search_web_resilient(effective_query, channel=ch, limit=limit)
    except Exception as exc:
        return {"ok": False, "source": f"{ch}-native", "channel": ch, "error": str(exc)}


def format_native_read(res: dict[str, Any], *, max_chars: int = 3500, grep: str | None = None, context: int = 0) -> str:
    if not res.get("ok"):
        return f"ERROR [{res.get('source', 'web')}]: {res.get('error', 'unknown error')}"
    hdr = f"[{res.get('source', 'web')}] {res.get('title', '')} | {res.get('url', '')}"
    body = str(res.get("text") or "").strip()
    if grep:
        body = grep_lines(body, grep, context=context)
    body = truncate_text(body, max_chars)
    return f"{hdr}\n---\n{body}"


def format_native_search(res: dict[str, Any], *, max_chars: int = 3500) -> str:
    if not res.get("ok"):
        return f"ERROR [{res.get('source', 'search')}]: {res.get('error', 'unknown error')}"
    items = res.get("items") or []
    lines = [f"[{res.get('source', 'search')}] {len(items)} result(s)"]
    for idx, it in enumerate(items, 1):
        lines.append(f"{idx}. {it.get('title', '')} | {it.get('url', '')}")
        if it.get("snippet"):
            lines.append(f"   {it['snippet']}")
    return truncate_text("\n".join(lines), max_chars)
