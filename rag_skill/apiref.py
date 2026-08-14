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
# The separator is generous because converters run the method badge straight into the
# path heading: DeepSeek's pages come out as `POST## /chat/completions`.
_LINE_RE = re.compile(
    rf"^[|\s>*_-]*[`*_ ]*(?P<method>{_M})[\s`*_#:]+(?P<path>/[^\s`*_|)\]]*)",
    re.M)
# Square/Fern render the method and the path as adjacent block elements, so the
# markdown ends up as two consecutive short lines. Vercel puts the full URL there
# instead, in backticks.
_SPLIT_RE = re.compile(
    rf"^(?P<method>{_M})\s*$\n+^[`\s]*(?P<path>(?:https?://)?/?[^\s`*_|)\]]+)`?",
    re.M)
# The canonical HTTP request line, as written inside a code fence. Microsoft Graph
# and many hand-written references declare the operation only this way.
_REQUEST_LINE_RE = re.compile(
    rf"^\s*(?P<method>{_M})\s+(?P<path>(?:https?://)?/[^\s`*_|)\]]*)(?:\s+HTTP/[\d.]+)?\s*$",
    re.M)
# `curl -X POST https://api.example.com/v1/things`, however it is laid out. Parsing
# the flag list positionally does not survive the way docs actually write cURL —
# backslash continuations and headers before the URL — so the command is taken as a
# span and read as a whole.
_CURL_START_RE = re.compile(r"\bcurl\b", re.I)
_URL_IN_CURL_RE = re.compile(r"https?://[^\s'\"`\\<>]+")
MAX_CURL_SPAN = 800
_PIPED_TO_SHELL_RE = re.compile(r"\|\s*(sudo\s+)?(\S*/)?(ba|z|fi|da|k)?sh\b")
_CURL_METHOD_RE = re.compile(r"-X\s*['\"]?([A-Za-z]+)|--request\s+['\"]?([A-Za-z]+)", re.I)
_CURL_BODY_RE = re.compile(r"(?:^|\s)(-d|--data(?:-raw|-binary|-urlencode)?|-F|--form)(?=\s)")

_CODE_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)

# How far into a page a declaration still counts as the page's opening statement.
LEAD_CHARS = 200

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
    # Markdown emphasis leaks into a path when the sample was bolded: `/cli.sh**`.
    path = re.sub(r"[*_`]+$", "", path)
    # `/v1//payments` and `/v1/payments` are the same route. Left alone they become
    # two candidates that split the title's vote and neither wins.
    path = re.sub(r"/{2,}", "/", path)
    if not path.startswith("/") or len(path) < 2:
        return None
    if _BAD_PATH_RE.search(path):
        return None
    # Reject prose that merely starts with a slash ("/or", "/etc").
    if not re.match(r"^/[\w{}:<>*.\-~/%+]*$", path):
        return None
    return path.split("?")[0].split("#")[0]


def _safe_urlparse(url: str):
    """urlparse raises on malformed hosts ("Invalid IPv6 URL" for a stray bracket).

    These strings come from documentation prose, so malformed ones are expected;
    one of them crashed a build of the GitLab docs outright.
    """
    try:
        return urlparse(url)
    except ValueError:
        return None


def _split_url(candidate: str) -> tuple[str, str | None]:
    """Split a matched target into (server, path). Vercel writes the whole URL."""
    if candidate.startswith(("http://", "https://")):
        parsed = _safe_urlparse(candidate)
        if parsed is None:
            return "", None
        return f"{parsed.scheme}://{parsed.netloc}", _clean_path(parsed.path)
    return "", _clean_path(candidate)


def _curl_commands(text: str):
    """Each cURL invocation in the text, as a single span.

    A command runs to the next blank line or fence: backslash continuations keep it
    on one logical line, which is exactly what a positional parse cannot follow.
    """
    for m in _CURL_START_RE.finditer(text):
        rest = text[m.end(): m.end() + MAX_CURL_SPAN]
        stops = [i for i in (rest.find("```"), rest.find("\n\n")) if i != -1]
        command = rest[:min(stops)] if stops else rest
        # `curl … | sh` installs software; the URL is a script, not an endpoint.
        if _PIPED_TO_SHELL_RE.search(command):
            continue
        yield command


def _curl_operations(text: str) -> list[Operation]:
    ops: list[Operation] = []
    for command in _curl_commands(text):
        url_match = _URL_IN_CURL_RE.search(command)
        if not url_match:
            continue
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
        parsed = _safe_urlparse(url_match.group(0))
        if parsed is None:
            continue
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
    # A fenced block whose line is exactly `METHOD /path` is the operation being
    # documented, not a sample: that is the HTTP request line, and prose cannot
    # accidentally take that shape.
    for fence in _CODE_FENCE_RE.findall(markdown):
        for m in _REQUEST_LINE_RE.finditer(fence):
            server, path = _split_url(m.group("path"))
            if path:
                found.append(Operation(m.group("method"), path, server,
                                       confidence=0.9, evidence="request-line"))
    for regex, evidence, score in ((_SPLIT_RE, "block", 0.85), (_LINE_RE, "line", 0.8)):
        for m in regex.finditer(body):
            server, path = _split_url(m.group("path"))
            if not path:
                continue
            # A page that opens by stating the operation is *about* that operation,
            # wherever it happens to live in the URL tree. Efí's account-creation page
            # begins with "**POST /v1/conta-simplificada**" and nothing else does.
            if m.start() <= LEAD_CHARS:
                found.append(Operation(m.group("method"), path, server,
                                       confidence=0.95, evidence="lead"))
            else:
                found.append(Operation(m.group("method"), path, server,
                                       confidence=score, evidence=evidence))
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

    The hard case is the guide that *calls* the API to demonstrate something else —
    Anthropic's "Search results" page shows a `curl .../v1/messages` sample but
    documents content blocks, not the Messages endpoint. Calling that an endpoint
    buries the real reference page under near-duplicates. So the weaker the evidence,
    the more corroboration is required: an explicit `METHOD /path` heading stands on
    its own, while a bare cURL sample only counts on a page that lives in the
    reference section of the docs.
    """
    ops = extract_operations(markdown)
    if not ops:
        return None
    # With no URL to judge by (direct API use, tests), treat the page as reference.
    reference = looks_like_reference_url(url) if url else True

    # A heading, or an opening line that states the operation, settles it on its own.
    declared = [o for o in ops if o.evidence in ("heading", "lead")]
    if declared:
        return _title_match(declared, url, title) or declared[0]

    # An HTTP request block lists the variants of one operation, most general first
    # (`GET /me/messages` before `GET /users/{id}/messages`). Document order decides,
    # not the title — the variants all match the title equally well.
    request_lines = [o for o in ops if o.evidence == "request-line"]
    if request_lines:
        return request_lines[0]

    strong = [o for o in ops if o.confidence >= 0.8]
    if strong:
        hinted = _title_match(strong, url, title)
        if hinted:
            return hinted
        return strong[0] if reference else None

    # cURL-only. On a reference page, samples that agree on one route settle it.
    # Anywhere else the page's own title has to name the route — "List Payments"
    # over `/v1/payments` is corroboration; "Search results" over `/v1/messages`
    # is not, which is what keeps concept guides out.
    if reference and len({o.path for o in ops}) == 1:
        return ops[0]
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
    parsed = _safe_urlparse(url)
    slug = parsed.path.rsplit("/", 1)[-1] if parsed else ""
    hint = _tokens(slug) | _tokens(title)
    if not hint:
        return None
    scored = sorted(((_overlap(_tokens(o.path), hint), o) for o in ops),
                    key=lambda t: -t[0])
    if not scored or scored[0][0] == 0:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None  # tie: no winner
    return scored[0][1]


_SECTION_HEADING_RE = re.compile(r"^(#{2,6})[ \t]+(?P<title>.+?)[ \t]*#*$", re.M)
# Below this, splitting a page is not worth the risk of mistaking a tutorial's steps
# for an API surface.
MIN_SPLIT_SECTIONS = 2
_STRUCTURAL = ("heading", "lead", "request-line", "block", "line")
# A cURL sample counts towards splitting only when it names its method outright:
# `-X GET` is a statement about the operation, an implicit GET is an illustration.
_EXPLICIT_CURL = 0.9


def split_operations(markdown: str) -> list[tuple[Operation, str, str]]:
    """Split a page that documents several operations into one section per operation.

    Some references put the whole API on one page: Stark Bank's lists 143 operations,
    each as a heading followed by its declaration. Emitting that as a single guide
    loses every one of them, and calling the page one endpoint is worse. Each section
    that opens by declaring an operation becomes its own document.

    Returns (operation, section title, section markdown), or an empty list when the
    page is not shaped that way.
    """
    headings = list(_SECTION_HEADING_RE.finditer(markdown))
    if len(headings) < MIN_SPLIT_SECTIONS:
        return []
    out: list[tuple[Operation, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(markdown)
        section = markdown[heading.start():end]
        op = _section_operation(section)
        if op is None or op.key() in seen:
            continue
        seen.add(op.key())
        out.append((op, heading.group("title").strip(), section))
    return out if len(out) >= MIN_SPLIT_SECTIONS else []


def _section_operation(section: str) -> Operation | None:
    """The operation a section declares up front, or None.

    The declaration has to be structural and near the top: a cURL sample halfway
    through a section is an illustration, not a heading for it.
    """
    ops = [o for o in extract_operations(section)
           if o.evidence in _STRUCTURAL
           or (o.evidence == "curl" and o.confidence >= _EXPLICIT_CURL)]
    if not ops:
        return None
    best = max(ops, key=lambda o: o.confidence)
    if best.confidence < 0.8:
        return None
    # The declaration must sit in the section's opening, not buried in its body.
    lead = section[:600]
    if not any(o.path in lead for o in ops if o.key() == best.key()):
        return None
    return best


def page_documents(markdown: str, url: str, title: str = "",
                   section_label: str = "") -> list[tuple[str, dict]]:
    """The documents one fetched page yields: usually one, sometimes one per operation."""
    sections = split_operations(markdown)
    if sections:
        return [(body, _operation_metadata(op, heading or f"{op.method} {op.path}",
                                           section_label))
                for op, heading, body in sections]
    meta = {"title": title, "section_label": section_label}
    meta.update(page_metadata(markdown, url, title))
    return [(markdown, meta)]


def _operation_metadata(op: Operation, title: str, section_label: str) -> dict:
    meta = {"title": title, "section_label": section_label,
            "operation": {"method": op.method, "path": op.path,
                          "evidence": op.evidence, "confidence": op.confidence}}
    if op.server:
        meta["server"] = op.server
    return meta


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
    parsed = _safe_urlparse(url)
    path = parsed.path.lower() if parsed else ""
    # `api-abertura-de-contas` is as much a reference section as `api` is.
    return bool(re.search(
        r"/(apis?|api[-_][\w-]*|rest([-_]?apis?)?|reference|endpoints?|methods?|operations?)(/|$)",
        path))
