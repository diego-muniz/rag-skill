"""Recognise an API endpoint in a documentation page that has no spec behind it.

Most vendors render their reference from an OpenAPI document, but plenty do not
publish it. Their reference pages still state the operation — as a `POST /v2/foo`
line, a heading, a table row, or the cURL sample — so the method and path can be
recovered from the prose with no model in the loop. Doing so is what turns a page
from a `guide` (prose, indexed by title) into an `endpoint` (indexed by method and
path, grouped with the rest of the API surface).

The bar for claiming a page is an endpoint is deliberately high: a stray `GET`
inside a paragraph is not evidence, so a match must come from a structural
position (heading, standalone line, code fence, table cell).
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_M = "|".join(METHODS)

# `## POST /v1/charges`, `### `DELETE /users/{id}``, `**PUT** /a/b`
_HEADING_RE = re.compile(
    rf"^#{{1,6}}\s+[`*_ ]*(?P<method>{_M})[`*_ ]*\s+[`*_ ]*(?P<path>/[^\s`*_)\]]*)",
    re.M | re.I)
# A standalone line, optionally inside backticks/bold, optionally as a table cell.
_LINE_RE = re.compile(
    rf"^[|\s>*_-]*[`*_ ]*(?P<method>{_M})[`*_ ]*[:\s]+[`*_ ]*(?P<path>/[^\s`*_|)\]]*)",
    re.M)
# Square/Fern render the method and the path as adjacent block elements, so the
# markdown ends up as two consecutive short lines.
_SPLIT_RE = re.compile(rf"^(?P<method>{_M})\s*$\n+^(?P<path>/[^\s`*_|)\]]+)\s*$", re.M)
# `curl -X POST https://api.example.com/v1/things`
_CURL_RE = re.compile(
    r"curl\s+(?P<flags>(?:-[^\s]+\s+(?:'[^']*'|\"[^\"]*\"|[^\s]+)\s+|--[a-z-]+\s+)*)"
    r"(?P<quote>['\"]?)(?P<url>https?://[^\s'\"\\]+)(?P=quote)",
    re.I)
_CURL_METHOD_RE = re.compile(r"-X\s*['\"]?([A-Za-z]+)|--request\s+['\"]?([A-Za-z]+)", re.I)
_CURL_BODY_RE = re.compile(r"(?:^|\s)(-d|--data(?:-raw|-binary|-urlencode)?|-F|--form)(?=\s)")

_CODE_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)

# Paths that are documentation URLs, asset paths or version-control noise rather
# than API routes.
_BAD_PATH_RE = re.compile(
    r"\.(md|html?|png|jpe?g|svg|css|js|pdf|zip)$|^/(docs?|guides?|blog|assets?|static|_next)/",
    re.I)


class Operation:
    __slots__ = ("method", "path", "server", "confidence", "evidence")

    def __init__(self, method: str, path: str, server: str = "",
                 confidence: float = 0.0, evidence: str = "") -> None:
        self.method = method.upper()
        self.path = path
        self.server = server
        self.confidence = confidence
        self.evidence = evidence

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Operation {self.method} {self.path} ({self.evidence} {self.confidence})>"

    def key(self) -> tuple[str, str]:
        return (self.method, self.path)


def _clean_path(path: str) -> str | None:
    path = path.strip().rstrip(".,;:")
    path = re.sub(r"[)\]]+$", "", path)
    if not path.startswith("/") or len(path) < 2:
        return None
    if _BAD_PATH_RE.search(path):
        return None
    # Reject prose that merely starts with a slash ("/or", "/etc").
    if not re.match(r"^/[\w{}:<>*.\-~/%+]*$", path):
        return None
    return path.split("?")[0].split("#")[0]


def _curl_operations(text: str) -> list[Operation]:
    ops: list[Operation] = []
    for m in _CURL_RE.finditer(text):
        # Look at the whole command, not just the part before the URL: `-d` often
        # follows it.
        tail = text[m.end(): m.end() + 600]
        command = m.group("flags") + " " + tail.split("```")[0]
        explicit = _CURL_METHOD_RE.search(command)
        if explicit:
            method = (explicit.group(1) or explicit.group(2)).upper()
            confidence = 0.9
        elif _CURL_BODY_RE.search(command):
            method, confidence = "POST", 0.6
        else:
            method, confidence = "GET", 0.5
        if method not in METHODS:
            continue
        parsed = urlparse(m.group("url"))
        path = _clean_path(parsed.path)
        if not path:
            continue
        server = f"{parsed.scheme}://{parsed.netloc}"
        ops.append(Operation(method, path, server, confidence, "curl"))
    return ops


def extract_operations(markdown: str) -> list[Operation]:
    """All operations a page states, best evidence first.

    Structural matches (headings, standalone `METHOD /path` lines) outrank cURL
    samples, because a page usually documents one operation but shows several
    requests — including unrelated setup calls.
    """
    found: list[Operation] = []
    body = _CODE_FENCE_RE.sub("\n", markdown)  # keep fences out of the line scan

    for m in _HEADING_RE.finditer(markdown):
        path = _clean_path(m.group("path"))
        if path:
            found.append(Operation(m.group("method"), path, confidence=1.0, evidence="heading"))
    for regex, evidence, score in ((_SPLIT_RE, "block", 0.85), (_LINE_RE, "line", 0.8)):
        for m in regex.finditer(body):
            path = _clean_path(m.group("path"))
            if path:
                found.append(Operation(m.group("method"), path, confidence=score,
                                       evidence=evidence))
    found.extend(_curl_operations(markdown))

    best: dict[tuple[str, str], Operation] = {}
    for op in found:
        prev = best.get(op.key())
        if prev is None or op.confidence > prev.confidence:
            if prev is not None and prev.server and not op.server:
                op.server = prev.server
            best[op.key()] = op
    return sorted(best.values(), key=lambda o: -o.confidence)


def primary_operation(markdown: str, url: str = "", title: str = "") -> Operation | None:
    """The one operation a reference page is *about*, or None if it is prose.

    A page that merely mentions requests (a tutorial, a changelog) usually shows
    several unrelated paths with weak evidence; a reference page states one
    operation structurally, or repeats a single one in its samples.
    """
    ops = extract_operations(markdown)
    if not ops:
        return None
    strong = [o for o in ops if o.confidence >= 0.8]
    if strong:
        # Prefer the operation whose path the title or URL slug corroborates.
        hinted = _title_match(strong, url, title)
        return hinted or strong[0]
    distinct_paths = {o.path for o in ops}
    if len(distinct_paths) == 1:
        return ops[0]
    # Several weak candidates: only claim an endpoint when the page's own title or
    # slug singles one of them out.
    return _title_match(ops, url, title)


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) > 2}


def _overlap(path_tokens: set[str], hint: set[str]) -> int:
    """Token overlap that tolerates the singular/plural split docs live with:
    a page titled "Retrieve a customer" documents `/v1/customers/{id}`."""
    score = 0
    for token in path_tokens:
        for other in hint:
            if token == other or (len(token) >= 4 and len(other) >= 4
                                  and (token.startswith(other) or other.startswith(token))):
                score += 1
                break
    return score


def _title_match(ops: list[Operation], url: str, title: str) -> Operation | None:
    """The operation the page's slug/title names, or None when it is ambiguous."""
    hint = _tokens(urlparse(url).path.rsplit("/", 1)[-1]) | _tokens(title)
    if not hint:
        return None
    scored = sorted(((_overlap(_tokens(o.path), hint), o) for o in ops),
                    key=lambda t: -t[0])
    if not scored or scored[0][0] == 0:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None  # tie: no winner
    return scored[0][1]


def page_metadata(markdown: str, url: str, title: str = "") -> dict:
    """Extra RawDoc metadata for a documentation page: its operation, if it has one."""
    op = primary_operation(markdown, url=url, title=title)
    if op is None:
        return {}
    meta: dict = {"operation": {"method": op.method, "path": op.path,
                                "evidence": op.evidence, "confidence": op.confidence}}
    if op.server:
        meta["server"] = op.server
    return meta


def looks_like_reference_url(url: str) -> bool:
    """Cheap pre-filter: does this URL sit in the API reference area of the docs?"""
    path = urlparse(url).path.lower()
    return bool(re.search(r"/(api|api-reference|reference|rest|endpoints?|methods)(/|$)", path))
