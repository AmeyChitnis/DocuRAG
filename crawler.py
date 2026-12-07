"""Bounded, same-origin documentation discovery and HTML extraction."""

import ipaddress
import posixpath
import re
import socket
import time
import zlib
from collections import deque
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

AGENT = "DocuRAG"
SAMPLE_URL = "https://docs.python.org/3.14/tutorial/"
HTML_LIMIT = 16_000_000
ROBOTS_LIMIT = 512_000
BODY_TIMEOUT = 20
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
BLOCK = set("h1 h2 h3 h4 h5 h6 p li pre dt dd td th blockquote".split())
SKIP = set("script style nav footer header aside template noscript svg form button".split())
ASSETS = re.compile(r"\.(pdf|zip|gz|png|jpe?g|webp|svg|ico|css|js|xml|json|ipynb|woff2?|mp4)$", re.I)
WIKI_NON_ARTICLE_NAMESPACES = set("special file image user talk template mediawiki help module media".split())


class CrawlError(ValueError):
    pass


def canonical(url):
    if not url or len(url) > 2048 or any(ord(c) < 33 or c == "\\" for c in url):
        raise CrawlError("Enter a valid public HTTP or HTTPS URL.")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode().lower().rstrip(".")
        port = parts.port
    except (ValueError, UnicodeError) as exc:
        raise CrawlError("Enter a valid public HTTP or HTTPS URL.") from exc
    if (parts.scheme not in {"https", "http"} or not re.fullmatch(r"[a-z0-9.-]+", host)
            or "." not in host or parts.username is not None
            or port not in {None, 443 if parts.scheme == "https" else 80}):
        raise CrawlError("Use a public HTTP or HTTPS hostname on its standard port.")
    path = parts.path or "/"
    if re.search(r"%(?:2f|5c|25|00)", path, re.I):
        raise CrawlError("The URL contains an unsupported encoded path.")
    path = re.sub(r"%2e", ".", path, flags=re.I)
    normalized = "/" + posixpath.normpath(path).lstrip("/")
    if path.endswith("/") and normalized != "/":
        normalized += "/"
    return urlunsplit((parts.scheme, host, quote(normalized, safe="/%:@!$&'()*+,;=-._~"), "", ""))


def public_addresses(host, port):
    addresses = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )))
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "ipv4_mapped", None):
            raise CrawlError("This hostname resolves to an address that cannot be crawled.")
    if not addresses:
        raise CrawlError("The documentation hostname could not be resolved.")
    return addresses


def is_wiki_system_link(parts):
    if not parts.hostname.endswith(".wiki.gg") or not parts.path.startswith("/wiki/"):
        return False
    namespace, colon, _ = unquote(parts.path.removeprefix("/wiki/")).partition(":")
    namespace = namespace.casefold().replace("_", " ")
    return bool(colon and (
        namespace in WIKI_NON_ARTICLE_NAMESPACES or namespace.endswith((" talk", " wiki"))
    ))


def read_body(response, maximum):
    encoding = response.getheader("Content-Encoding", "identity").strip().lower()
    if encoding not in {"identity", "gzip"}:
        raise CrawlError(f"The site used unsupported content encoding ({encoding}).")
    size_error = f"The response exceeded the per-page size limit ({maximum:,} bytes)."
    length = response.getheader("Content-Length", "")
    if length.isdecimal() and len(length) <= 12 and int(length) > maximum:
        raise CrawlError(size_error)

    decoder = zlib.decompressobj(wbits=31) if encoding == "gzip" else None
    deadline = time.monotonic() + BODY_TIMEOUT
    body = bytearray()
    downloaded = 0
    try:
        while block := response.read1(64_000):
            if time.monotonic() > deadline:
                raise CrawlError(f"The response exceeded the {BODY_TIMEOUT}-second download limit.")
            downloaded += len(block)
            if downloaded > maximum:
                raise CrawlError(size_error)
            body.extend(decoder.decompress(block, maximum - len(body) + 1) if decoder else block)
            if len(body) > maximum:
                raise CrawlError(size_error)
    except TimeoutError as exc:
        raise CrawlError("The site stopped responding while the page was downloading.") from exc
    except zlib.error as exc:
        raise CrawlError("The site returned an invalid gzip response.") from exc
    if decoder and (not decoder.eof or decoder.unused_data):
        raise CrawlError("The site returned an incomplete or unsupported gzip response.")
    return body


def fetch(url, *, robots=False):
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    port = 443 if secure else 80
    addresses = public_addresses(parts.hostname, port)
    connection = (HTTPSConnection if secure else HTTPConnection)(parts.hostname, port, timeout=6)

    def connect_pinned(_address, timeout, source_address=None):
        # Keep the original hostname for Host and TLS verification. Connect only to checked IPs.
        last_error = None
        for address in sorted(addresses, key=lambda value: ":" in value)[:4]:
            try:
                return socket.create_connection((address, port), timeout, source_address)
            except OSError as exc:
                last_error = exc
        raise last_error

    connection._create_connection = connect_pinned
    try:
        connection.request("GET", parts.path, headers={
            "User-Agent": f"{AGENT}/0.1", "Accept-Encoding": "gzip", "Connection": "close"
        })
        with connection.getresponse() as response:
            location = response.getheader("Location")
            if response.status != 200:
                return response.status, location, ""
            content_type = response.headers.get_content_type()
            if not robots and content_type not in {"text/html", "application/xhtml+xml"}:
                raise CrawlError("The response is not an HTML documentation page.")
            body = read_body(response, ROBOTS_LIMIT if robots else HTML_LIMIT)
            charset = response.headers.get_content_charset() or "utf-8"
            try:
                return response.status, location, body.decode(charset, errors="replace")
            except LookupError:
                return response.status, location, body.decode("utf-8", errors="replace")
    finally:
        connection.close()


@dataclass(frozen=True)
class Passage:
    url: str
    title: str
    heading: str
    text: str


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.blocks = []
        self.title = []
        self.links = []
        self.buffer = []
        self.block = None

    def flush(self):
        if self.block:
            tag, anchor, region, _ = self.block
            raw = "".join(self.buffer)
            clean = raw.strip() if tag == "pre" else " ".join(raw.replace("¶", "").split())
            if clean:
                if tag == "infobox-value" and self.blocks:
                    before, _, label_region, label = self.blocks[-1]
                    if before == "infobox-label" and region == label_region:
                        self.blocks.pop()
                        tag, clean = "infobox-field", f"{label.rstrip(':')}: {clean}"
                self.blocks.append((tag, anchor, region, clean))
        self.block = None
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").lower().split())
        parent_skip, parent_region, parent_anchor = self.stack[-1][1:] if self.stack else (False, 0, "")
        excluded_tag = tag in SKIP and not (tag == "aside" and "portable-infobox" in classes)
        skip = parent_skip or excluded_tag or attrs.get("role") in {"navigation", "banner", "contentinfo"} or (
            "hidden" in attrs or bool(classes & {"headerlink", "sphinxsidebar", "related", "breadcrumb", "toc"})
        )
        region = 1 if tag in {"main", "article"} or attrs.get("role") == "main" or "document" in classes else parent_region
        anchor = (attrs.get("id") or parent_anchor) if tag == "section" or tag in BLOCK or tag == "div" else parent_anchor
        if tag not in VOID:
            if len(self.stack) >= 256:
                raise CrawlError("The HTML exceeded the crawler's nesting limit.")
            self.stack.append((tag, skip, region, anchor))
        if tag == "a" and (href := attrs.get("href")) and len(href) <= 2048:
            self.links.append((region if not skip else -1, href))
        if skip:
            return
        field_label = classes & {"pi-data-label", "druid-label"}
        field_value = classes & {"pi-data-value", "druid-data"}
        if field_label or field_value:
            self.flush()
            kind = "infobox-label" if field_label else "infobox-value"
            self.block = kind, anchor, region, len(self.stack) - 1
        elif self.block and self.block[0] == "infobox-value":
            if tag in BLOCK or tag == "br":
                self.buffer.append(" ")
        elif tag in BLOCK:
            self.flush()
            kind = "api-signature" if tag == "dt" and "sig-object" in classes and attrs.get("id") else tag
            self.block = kind, anchor, region, len(self.stack) - 1
        elif tag == "br" and self.block:
            self.buffer.append("\n")

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                if self.block and not self.stack[index][1] and (
                    self.block[3] >= index
                ):
                    self.flush()
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] == "title":
            self.title.append(data)
        elif self.stack and not self.stack[-1][1] and self.block:
            self.buffer.append(data)


def parse_page(url, html):
    parser = DocumentParser()
    parser.feed(html)
    parser.close()
    parser.flush()
    region = max((block[2] for block in parser.blocks), default=0)
    blocks = [block for block in parser.blocks if block[2] == region]
    title = next((block[3] for block in blocks if block[0] == "h1"), " ".join("".join(parser.title).split()))
    title = (title or urlsplit(url).hostname)[:240]
    heading, anchor = title, ""
    sections = []
    lines = []
    for tag, block_anchor, _, clean in blocks:
        if tag == "infobox-label":
            continue
        if tag == "api-signature":
            if lines:
                sections.append((heading, anchor, lines))
            heading, anchor, lines = block_anchor[:240], block_anchor, [clean]
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            if lines:
                sections.append((heading, anchor, lines))
            heading, anchor, lines = clean[:240], block_anchor, []
        else:
            lines.append(clean)
    if lines:
        sections.append((heading, anchor, lines))
    # Prioritize links in the article, then discover pages from site navigation.
    links = dict.fromkeys(href for link_region, href in parser.links if link_region == region)
    for _, href in parser.links:
        links.setdefault(href)
    fields = {clean for tag, _, _, clean in blocks if tag == "infobox-field"}
    passages = []
    for heading, anchor, lines in sections:
        citation = f"{url}#{quote(anchor)}" if anchor else url
        for chunk in chunks(lines):
            if len(chunk) >= 40 or any(line in fields for line in chunk.split("\n\n")):
                passages.append(Passage(citation, title, heading, chunk))
                if len(passages) >= 180:
                    return passages, list(links)
    return passages, list(links)


def chunks(lines):
    # Pack adjacent blocks into a passage, keeping code indentation and a little overlap.
    pending = ""
    for line in lines:
        if len(pending) + len(line) > 1250 and pending:
            yield pending
            tail = pending[-240:] if len(pending) > 350 else ""
            pending = (tail.partition(". ")[2] or tail.partition(" ")[2]).strip()
        start = 0
        while len(line) - start > 1250:
            cutoff = start + 900
            end = max(cutoff, line.rfind(" ", cutoff, start + 1250),
                      line.rfind("\n", cutoff, start + 1250))
            yield (pending + "\n\n" + line[start:end]).strip()
            pending = ""
            start = end - 120
            while start < len(line) and line[start].isspace():
                start += 1
        pending = (pending + "\n\n" + line[start:]).strip()
    if pending:
        yield pending


def crawl(seed, limit, update=lambda **_: None, request=fetch):
    seed = canonical(seed)
    parts = urlsplit(seed)
    origin = f"{parts.scheme}://{parts.netloc}"
    scope = parts.path if parts.path.endswith("/") else (
        posixpath.dirname(parts.path) + "/" if "." in parts.path.rsplit("/", 1)[-1]
        else parts.path + "/"
    )
    scope = "/" + scope.lstrip("/")
    delay, last_request = 0.8, None

    def in_scope(url):
        candidate = urlsplit(url)
        return (candidate.scheme, candidate.netloc) == (parts.scheme, parts.netloc) and (
            url == seed or candidate.path.startswith(scope)
        )

    def paced(url, **kwargs):
        nonlocal last_request
        if last_request is not None:
            time.sleep(max(0, delay - (time.monotonic() - last_request)))
        try:
            return request(url, **kwargs)
        finally:
            last_request = time.monotonic()

    def get(url, policy=None):
        for _ in range(5):
            if policy and not policy.can_fetch(AGENT, url):
                raise CrawlError("Blocked by robots.txt.")
            status, location, body = paced(url, robots=policy is None)
            if status not in {301, 302, 303, 307, 308} or not location:
                return url, status, body
            url = canonical(urljoin(url, location))
            if not (in_scope(url) if policy else urlsplit(url)[:2] == parts[:2]):
                raise CrawlError("A redirect left the crawl scope.")
        raise CrawlError("Too many redirects.")

    update(stage="robots", message="Checking robots.txt", current=origin + "/robots.txt")
    try:
        _, status, body = get(origin + "/robots.txt")
    except (OSError, HTTPException) as exc:
        raise CrawlError("Could not reach the site to verify robots.txt.") from exc
    policy = RobotFileParser()
    if status in {404, 410}:
        policy.allow_all = True
    elif status == 200:
        if body.lstrip().startswith("<"):
            raise CrawlError("The site returned HTML for robots.txt.")
        policy.parse(body.splitlines())
    else:
        raise CrawlError(f"Could not verify robots.txt (HTTP {status}).")
    rate = policy.request_rate(AGENT)
    if rate and rate.requests:
        delay = max(delay, rate.seconds / rate.requests)
    delay = max(delay, policy.crawl_delay(AGENT) or 0)
    if delay > 30:
        raise CrawlError("The site's required crawl delay exceeds this demo's 30-second limit.")

    queue, seen = deque([seed]), {seed}
    finished, indexed_urls, passages = set(), set(), []
    attempted = skipped = 0
    attempt_limit = min(120, limit * 3)
    last_error = ""
    while queue and len(indexed_urls) < limit and attempted < attempt_limit:
        url = queue.popleft()
        if url in finished:
            continue
        attempted += 1
        update(stage="crawl", message="Reading documentation", current=url,
               attempted=attempted, pages=len(indexed_urls), queued=len(queue), skipped=skipped)
        try:
            resolved, status, html = get(url, policy)
            if status in {429, 503}:
                last_error = f"The site asked the crawler to slow down (HTTP {status})."
                skipped += 1
                break
            if resolved in finished:
                continue
            finished.add(resolved)
            if status != 200:
                raise CrawlError(f"The page returned HTTP {status}.")
            found, links = parse_page(resolved, html)
            if found:
                passages.extend(found)
                indexed_urls.add(resolved)
            else:
                skipped += 1
                last_error = "A page contained no readable documentation."
            for link in links:
                if not link or link.startswith(("#", "?")) or len(seen) >= 450:
                    continue
                try:
                    target = canonical(urljoin(resolved, link))
                except ValueError:
                    continue
                target_parts = urlsplit(target)
                if (target not in seen and in_scope(target) and not ASSETS.search(target_parts.path)
                        and not is_wiki_system_link(target_parts)):
                    seen.add(target)
                    queue.append(target)
        except (CrawlError, OSError, HTTPException) as exc:
            skipped += 1
            last_error = str(exc) if isinstance(exc, CrawlError) else "A page could not be reached."
    if not passages:
        raise CrawlError(last_error or "No readable documentation was found in the crawl scope.")
    update(stage="index", message="Building the search index", current="", attempted=attempted,
           pages=len(indexed_urls), queued=0, skipped=skipped, detail=last_error if skipped else "")
    return passages
