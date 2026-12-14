"""Bounded public-article evidence for selected news, never a fact verdict.

No cookies, authentication, proxy credentials, or private IPs. Redirects are bounded and revalidated.
Fetched text is untrusted article data and may be incomplete or blocked.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Mapping
from urllib.parse import urlsplit, urljoin
from urllib.robotparser import RobotFileParser

USER_AGENT = "MirAIONBriefingBot/1.0"
MAX_PAGE_BYTES = 4 * 1024 * 1024
MAX_EXCERPT_CHARS = 16000
TIMEOUT_SEC = 4
BATCH_TIMEOUT_SEC = 10


class _ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.article_depth = 0
        self.body_depth = 0
        self.body_seen = False
        self.body_text = []
        self.paywall = False
        self.article_seen = False
        self.current_article_selected = False
        self.article_stopped = False
        self.main_stopped = False
        self.heading_depth = 0
        self.main_depth = 0
        self.hidden = 0
        self.articles = []
        self.main = []

    def handle_starttag(self, tag, attrs):
        attributes = " ".join(str(value or "") for name, value in attrs if name in {"id", "class", "data-test"})
        if re.search(r"paywall|meteredPaywallPreview", attributes, re.I):
            self.paywall = True
        void = tag in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
        if self.body_depth and not void:
            self.body_depth += 1
        elif not self.body_seen and tag in {"div", "section"} and re.search(r"article-view-content|articleViewCon|ArticleBody-articleBody|article-body-content", attributes, re.I):
            self.body_seen = True
            self.body_depth = 1
        if tag in {"script", "style", "noscript", "nav", "footer", "header", "aside"}:
            self.hidden += 1
        if tag in {"h2", "h3"}:
            self.heading_depth += 1
        if tag == "article":
            if self.article_depth == 0:
                self.current_article_selected = not self.article_seen
                self.article_seen = True
            self.article_depth += 1
        if tag == "main":
            self.main_depth += 1

    def handle_endtag(self, tag):
        if self.body_depth and tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.body_depth = max(0, self.body_depth - 1)
        if tag in {"script", "style", "noscript", "nav", "footer", "header", "aside"}:
            self.hidden = max(0, self.hidden - 1)
        if tag in {"h2", "h3"}:
            self.heading_depth = max(0, self.heading_depth - 1)
        if tag == "article":
            self.article_depth = max(0, self.article_depth - 1)
            if not self.article_depth:
                self.current_article_selected = False
        if tag == "main":
            self.main_depth = max(0, self.main_depth - 1)
        if tag in {"p", "li", "h1", "h2", "h3"}:
            if self.article_depth and self.current_article_selected:
                self.articles.append("\n")
            if self.main_depth:
                self.main.append("\n")

    def handle_data(self, data):
        if self.hidden:
            return
        if self.body_depth:
            self.body_text.append(data + " ")
        if self.heading_depth and data.strip().lower() in {"most popular", "related articles", "related stories", "recommended stories"}:
            if self.article_depth and self.current_article_selected:
                self.article_stopped = True
            elif self.main_depth and not self.article_depth:
                self.main_stopped = True
        if self.article_depth and self.current_article_selected and not self.article_stopped:
            self.articles.append(data)
        elif self.main_depth and not self.article_depth and not self.main_stopped:
            self.main.append(data)


def _target(url: str):
    parsed = urlsplit(str(url))
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("UNSAFE_URL")
    if parsed.port not in (None, 443) or len(url) > 4096:
        raise ValueError("UNSAFE_URL")
    host = parsed.hostname.encode("idna").decode("ascii")
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = list(dict.fromkeys(x[4][0] for x in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("NONPUBLIC_ADDRESS")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    return host, ips[0], path


def _get(host: str, ip: str, path: str, limit: int):
    # Pin the already checked public IP, while retaining the host for TLS SNI
    # and certificate verification. No redirects are followed.
    conn = http.client.HTTPSConnection(host, timeout=TIMEOUT_SEC, context=ssl.create_default_context())
    try:
        sock = socket.create_connection((ip, 443), timeout=TIMEOUT_SEC)
        conn.sock = conn._context.wrap_socket(sock, server_hostname=host)
        conn.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9"})
        resp = conn.getresponse()
        data = resp.read(limit + 1)
        return resp.status, resp.getheader("Content-Type", ""), data, resp.getheader("Location", "")
    finally:
        conn.close()


def fetch_article_evidence(url: str) -> dict:
    observed = datetime.now(timezone.utc).isoformat()
    result = {"status": "UNAVAILABLE", "url": str(url), "observed_at": observed}
    try:
        current = str(url)
        for hop in range(3):
            host, ip, path = _target(current)
            status, _, robots, _ = _get(host, ip, "/robots.txt", 256 * 1024)
            if status == 200 and len(robots) <= 256 * 1024:
                policy = RobotFileParser()
                policy.parse(robots.decode("utf-8", errors="replace").splitlines())
                if not policy.can_fetch(USER_AGENT, current):
                    result["reason"] = "ROBOTS_DISALLOWED"
                    return result
            elif status not in (404, 410):
                result["reason"] = "ROBOTS_UNAVAILABLE"
                return result
            status, content_type, body, location = _get(host, ip, path, MAX_PAGE_BYTES)
            if status in (301, 302, 303, 307, 308) and location and hop < 2:
                current = urljoin(current, location)
                continue
            if status != 200 or "html" not in content_type.lower() or len(body) > MAX_PAGE_BYTES:
                result["reason"] = "HTTP_OR_CONTENT_UNAVAILABLE"
                return result
            break
        result["resolved_url"] = current
        page = body.decode("utf-8", errors="replace")
        parser = _ArticleParser()
        parser.feed(page)
        if parser.paywall:
            result["reason"] = "PAYWALL_OR_METERED"
            return result
        text = " ".join("".join(parser.body_text or parser.articles or parser.main).split())
        if len(text) < 100:
            result["reason"] = "ARTICLE_TEXT_UNAVAILABLE"
            return result
        result.update(status="EXTRACTED", text=text[:MAX_EXCERPT_CHARS],
                      text_sha256=hashlib.sha256(text[:MAX_EXCERPT_CHARS].encode()).hexdigest(),
                      extraction="ARTICLE_OR_MAIN_HTML", complete=False)
        return result
    except (OSError, ValueError, UnicodeError, http.client.HTTPException):
        result["reason"] = "FETCH_FAILED"
        return result


def fetch_selected_articles(urls) -> dict:
    """Fetch a bounded batch in parallel; unresolved items remain unavailable."""
    urls = list(dict.fromkeys(str(x) for x in urls if x))
    pool = ThreadPoolExecutor(max_workers=min(5, max(1, len(urls))))
    pending = {pool.submit(fetch_article_evidence, url): url for url in urls}
    done, remaining = wait(pending, timeout=BATCH_TIMEOUT_SEC)
    out = {pending[f]: f.result() if not f.exception() else
           {"status": "UNAVAILABLE", "url": pending[f], "reason": "FETCH_FAILED"} for f in done}
    for f in remaining:
        cancelled = f.cancel()
        out[pending[f]] = {"status": "UNAVAILABLE", "url": pending[f],
                           "reason": "NOT_STARTED_DEADLINE" if cancelled else "BATCH_TIMEOUT"}
    for url in urls:
        out.setdefault(url, {"status": "UNAVAILABLE", "url": url, "reason": "FETCH_FAILED"})
    pool.shutdown(wait=False, cancel_futures=True)
    return out


def enrich_today_selected(runtime_input: Mapping) -> dict:
    """Attach one evidence result to each exact selected news URL."""
    import copy
    out = copy.deepcopy(dict(runtime_input))
    items = out.get("top_market_news") or []
    urls = [item.get("canonical_url") or item.get("url") for item in items[:3] if isinstance(item, dict)]
    evidence = fetch_selected_articles(urls)
    for item in items[:3]:
        if isinstance(item, dict):
            url = item.get("canonical_url") or item.get("url")
            item["article_evidence"] = evidence.get(url, {"status": "UNAVAILABLE", "reason": "NO_ARTICLE_URL"})
    return out


def enrich_keysuri_selected(source_pack: dict, prompt_input: Mapping) -> int:
    """Attach article evidence only to matching selected source IDs and URLs."""
    top = prompt_input.get("top_5_news") or {}
    items = [item for item in top.get("items", []) if isinstance(item, Mapping)] if isinstance(top, Mapping) else []
    # Start with one source per selected article before additional sources.
    # This prevents a multi-source first story from starving a later story.
    ids_by_article = [[str(sid) for sid in (item.get("source_ids") or [])] for item in items]
    order = list(dict.fromkeys([ids[0] for ids in ids_by_article if ids] +
                               [sid for ids in ids_by_article for sid in ids[1:]]))
    rows_by_id = {str(row.get("source_id") or ""): row
                  for key in ("sources", "backfill_sources") for row in (source_pack.get(key) or [])
                  if isinstance(row, dict)}
    rows = [rows_by_id[sid] for sid in order if sid in rows_by_id]
    evidence = fetch_selected_articles([x.get("source_url") for x in rows])
    for row in rows:
        url = row.get("source_url")
        row["article_evidence"] = evidence.get(url, {"status": "UNAVAILABLE", "reason": "NO_ARTICLE_URL"})
    return len(rows)
