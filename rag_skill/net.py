from __future__ import annotations

import hashlib
import json
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

_RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchBlockedError(Exception):
    """URL disallowed by the host's robots.txt."""


class FetchResult(BaseModel):
    url: str
    status: int
    headers: dict[str, str]
    text: str
    from_cache: bool = False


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
        self._last_hit: dict[str, float] = {}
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
        if origin not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                resp = self._client.get(f"{origin}/robots.txt")
                if resp.status_code == 200:
                    rp.parse(resp.text.splitlines())
                    self._robots[origin] = rp
                else:
                    self._robots[origin] = None  # sem robots => tudo permitido
            except httpx.HTTPError:
                self._robots[origin] = None
        return self._robots[origin]

    def _cache_path(self, url: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        elapsed = time.monotonic() - self._last_hit.get(host, 0.0)
        wait = self.delay_ms / 1000.0 - elapsed
        if wait > 0:
            time.sleep(wait)
        self._last_hit[host] = time.monotonic()

    def get(self, url: str) -> FetchResult:
        if self.respect_robots:
            rp = self._robots_for(url)
            if rp is not None and not rp.can_fetch(self.user_agent, url):
                raise FetchBlockedError(f"robots.txt disallows {url} (use --ignore-robots for internal docs)")

        cpath = self._cache_path(url)
        if cpath and cpath.exists() and not self.refresh:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            data.pop("from_cache", None)
            return FetchResult(**data, from_cache=True)

        resp: httpx.Response | None = None
        for attempt in range(3):
            self._throttle(url)
            try:
                resp = self._client.get(url)
            except httpx.HTTPError:
                resp = None
            if resp is not None and resp.status_code not in _RETRY_STATUSES:
                break
            if attempt < 2:
                time.sleep(self.retry_base * (2 ** attempt))
        if resp is None:
            return FetchResult(url=url, status=0, headers={}, text="")
        result = FetchResult(url=str(resp.url), status=resp.status_code,
                             headers={k.lower(): v for k, v in resp.headers.items()},
                             text=resp.text)
        if cpath and resp.status_code == 200:
            cpath.write_text(result.model_dump_json(exclude={"from_cache"}), encoding="utf-8")
        return result
