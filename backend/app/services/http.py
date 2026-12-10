"""Async HTTP with timeouts, retry, exponential backoff and rate-limit handling.

Every failure surfaces as a SourceError with a `kind`, so callers can decide what to do:
auth / not_found / config -> permanent, never retried
rate_limited / server / network -> retried with backoff, then raised
"""
import asyncio
import random
from concurrent.futures import ThreadPoolExecutor

import httpx

from ..config import settings


class SourceError(Exception):
    def __init__(self, kind: str, message: str, status: int | None = None):
        super().__init__(f"{kind}: {message}")
        self.kind, self.status = kind, status


_transport = None          # tests inject httpx.MockTransport
_sleep = asyncio.sleep


def set_transport(t):
    global _transport
    _transport = t


def set_sleep(fn):
    global _sleep
    _sleep = fn


def run_sync(coro):
    """Run a coroutine from sync code, also when a loop is already running in this thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, coro).result()


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return min(float(r.headers.get("retry-after", "")), 120.0)
    except ValueError:
        return None


async def request(method: str, url: str, *, params=None, json=None, headers=None,
                  retries: int | None = None, timeout: float | None = None) -> httpx.Response:
    retries = settings.http_retries if retries is None else retries
    hdrs = {"User-Agent": settings.user_agent, "Accept": "application/json, text/xml, */*", **(headers or {})}
    last: SourceError | None = None
    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout or settings.http_timeout, transport=_transport,
                                         follow_redirects=True) as c:
                r = await c.request(method, url, params=params, json=json, headers=hdrs)
        except httpx.HTTPError as exc:
            last, wait = SourceError("network", f"{type(exc).__name__} for {url}"), None
        else:
            if r.status_code < 400:
                return r
            if r.status_code in (401, 403):
                raise SourceError("auth", f"HTTP {r.status_code} for {url}", r.status_code)
            if r.status_code in (404, 410):
                raise SourceError("not_found", f"HTTP {r.status_code} for {url}", r.status_code)
            if r.status_code == 429:
                last, wait = SourceError("rate_limited", f"HTTP 429 for {url}", 429), _retry_after(r)
            elif r.status_code >= 500:
                last, wait = SourceError("server", f"HTTP {r.status_code} for {url}", r.status_code), _retry_after(r)
            else:
                raise SourceError("config", f"HTTP {r.status_code} for {url}", r.status_code)
        if attempt < retries:
            await _sleep(wait if wait is not None else min(2 ** attempt + random.random(), 30))
    raise last


async def get_json(url: str, **kw):
    r = await request("GET", url, **kw)
    try:
        return r.json()
    except ValueError:
        raise SourceError("parse", f"response from {url} was not JSON")


async def post_json(url: str, json: dict, **kw):
    r = await request("POST", url, json=json, **kw)
    try:
        return r.json()
    except ValueError:
        raise SourceError("parse", f"response from {url} was not JSON")


async def get_text(url: str, **kw) -> str:
    return (await request("GET", url, **kw)).text
