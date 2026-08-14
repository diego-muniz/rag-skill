from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import socket
import threading
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

_RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchBlockedError(Exception):
    """URL disallowed by the host's robots.txt."""


# A rate limit answered in half a second is not respected. Wait like we mean it, and
# obey Retry-After when the host states one.
_RATE_LIMIT_BASE = 5.0
MAX_RETRY_AFTER = 60.0


_private_cache: dict[str, bool] = {}
_private_lock = threading.Lock()


def is_private_url(url: str) -> bool:
    """True when the URL resolves to a loopback, private or link-local address.

    Used to decide whether a URL *discovered in someone else's page* may be
    fetched. A documentation site we do not control can name any URL it likes,
    including http://169.254.169.254/ — the cloud metadata service.
    """
    host = urlparse(url).hostname
    if not host:
        return False
    with _private_lock:
        if host in _private_cache:
            return _private_cache[host]
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, ValueError):
        # Unresolvable: the fetch will fail anyway, and calling it private would
        # only hide the real error.
        verdict = False
    else:
        verdict = any(
            ipaddress.ip_address(info[4][0]).is_private
            or ipaddress.ip_address(info[4][0]).is_loopback
            or ipaddress.ip_address(info[4][0]).is_link_local
            or ipaddress.ip_address(info[4][0]).is_reserved
            for info in infos)
    with _private_lock:
        _private_cache[host] = verdict
    return verdict


def _explain(exc: Exception) -> str:
    """Turn a transport exception into something a person can act on."""
    text = str(exc)
    if "nodename nor servname" in text or "Name or service not known" in text \
            or "getaddrinfo" in text:
        return "DNS does not resolve — check the hostname"
    if isinstance(exc, httpx.ConnectTimeout) or "timed out" in text.lower():
        return "connection timed out — the host may be slow, blocked or behind a proxy"
    if "SSL" in text or "CERTIFICATE" in text:
        return "TLS handshake failed — often a proxy intercepting the connection"
    if isinstance(exc, httpx.ConnectError):
        return f"connection refused ({text[:60]})"
    return f"{type(exc).__name__}: {text[:60]}"


class FetchResult(BaseModel):
    url: str
    status: int
    headers: dict[str, str]
    text: str
    from_cache: bool = False
    # Why status is 0, in words a person can act on ("DNS does not resolve" is a typo
    # in the URL; "timed out" is a network or proxy problem).
    error: str = ""


class FetchSession:
    def __init__(self, cache_dir: Path | None = None, *, user_agent: str = "rag-skill/0.1",
                 timeout: float = 30.0, delay_ms: int = 200, retry_base: float = 0.5,
                 respect_robots: bool = True, refresh: bool = False) -> None:
        self.cache_dir = cache_dir
        self.user_agent = user_agent
        self.delay_ms = delay_ms
        self.retry_base = retry_base
        self.respect_robots = respect_robots
        self.refresh = refresh
        self._client = httpx.Client(timeout=timeout, follow_redirects=True,
                                    headers={"User-Agent": user_agent})
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.robots_exempt_used: list[str] = []
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def __enter__(self) -> "FetchSession":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _robots_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
        with self._lock:
            if origin in self._robots:
                return self._robots[origin]
        rp = urllib.robotparser.RobotFileParser()
        parsed = None
        try:
            resp = self._client.get(f"{origin}/robots.txt")
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                parsed = rp
        except httpx.HTTPError:
            parsed = None
        with self._lock:
            self._robots.setdefault(origin, parsed)
            return self._robots[origin]

    def _cache_path(self, url: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        with self._lock:
            now = time.monotonic()
            slot = max(self._next_slot.get(host, now), now)
            self._next_slot[host] = slot + self.delay_ms / 1000.0
        wait = slot - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _backoff(self, resp: httpx.Response | None, attempt: int) -> float:
        """How long to wait before retrying, honouring the host's own instruction."""
        if resp is not None and resp.status_code in (429, 503):
            header = resp.headers.get("retry-after", "")
            if header.strip().isdigit():
                return min(float(header.strip()), MAX_RETRY_AFTER)
            return _RATE_LIMIT_BASE * (2 ** attempt)
        return self.retry_base * (2 ** attempt)

    def get(self, url: str, *, robots_exempt: bool = False) -> FetchResult:
        """Fetch a URL.

        `robots_exempt` is for the narrow case of a single machine-readable API
        descriptor (an OpenAPI spec or a spec catalog) that the vendor publishes and
        documents publicly, but that sits on an API host whose robots.txt blanket-
        disallows crawlers. It fetches one named document, never a crawl, and every
        use is recorded in the build report.
        """
        if self.respect_robots and not robots_exempt:
            rp = self._robots_for(url)
            if rp is not None and not rp.can_fetch(self.user_agent, url):
                raise FetchBlockedError(f"robots.txt disallows {url} (use --ignore-robots for internal docs)")
        if robots_exempt and self.respect_robots:
            with self._lock:
                if url not in self.robots_exempt_used:
                    self.robots_exempt_used.append(url)

        cpath = self._cache_path(url)
        if cpath and cpath.exists() and not self.refresh:
            try:
                data = json.loads(cpath.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = None  # torn/corrupt cache entry: refetch below
            if data is not None:
                data.pop("from_cache", None)
                return FetchResult(**data, from_cache=True)

        resp: httpx.Response | None = None
        last_error = ""
        for attempt in range(3):
            self._throttle(url)
            try:
                resp = self._client.get(url)
            except httpx.HTTPError as exc:
                resp, last_error = None, _explain(exc)
            if resp is not None and resp.status_code not in _RETRY_STATUSES:
                break
            if attempt < 2:
                time.sleep(self._backoff(resp, attempt))
        if resp is None:
            return FetchResult(url=url, status=0, headers={}, text="",
                               error=last_error or "connection failed")
        result = FetchResult(url=str(resp.url), status=resp.status_code,
                             headers={k.lower(): v for k, v in resp.headers.items()},
                             text=resp.text)
        if cpath and resp.status_code == 200:
            tmp = cpath.with_suffix(f".tmp-{threading.get_ident()}")
            tmp.write_text(result.model_dump_json(exclude={"from_cache"}), encoding="utf-8")
            os.replace(tmp, cpath)
        return result

    def prefetch(self, urls: list[str], max_concurrency: int = 4) -> None:
        """Warm the disk cache concurrently. No-op without cache_dir."""
        if not self.cache_dir or not urls:
            return
        from concurrent.futures import ThreadPoolExecutor

        def _one(url: str) -> None:
            try:
                self.get(url)
            except FetchBlockedError:
                pass

        with ThreadPoolExecutor(max_workers=max_concurrency) as pool:
            list(pool.map(_one, dict.fromkeys(urls)))
