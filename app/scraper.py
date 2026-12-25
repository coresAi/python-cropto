"""Scrape chain rankings from https://defillama.com/chains without using their API.

The page is server-side rendered by Next.js and ships the complete dataset in an
embedded ``<script id="__NEXT_DATA__">`` JSON blob, so a plain HTTP GET of the
HTML is enough — no API key, no headless browser, no XHR endpoints.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx

CHAINS_URL = "https://defillama.com/chains"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
DEFAULT_TTL_SECONDS = 60.0
DEFAULT_TIMEOUT_SECONDS = 30.0

_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.DOTALL,
)


class ScrapeError(RuntimeError):
    """Raised when the page cannot be fetched or parsed."""


# --------------------------------------------------------------------------- #
# Pure parsing helpers (easy to unit test)
# --------------------------------------------------------------------------- #
def slugify(name: str) -> str:
    """``Hyperliquid L1`` -> ``hyperliquid-l1`` (matches the site's URL slugs)."""
    return "-".join(name.strip().lower().split())


def extract_raw_chains(html: str) -> list[dict[str, Any]]:
    """Extract the raw ``props.pageProps.chains`` array from the page HTML."""
    match = _NEXT_DATA_RE.search(html)
    if not match:
        raise ScrapeError("Could not find __NEXT_DATA__ in page HTML")
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise ScrapeError(f"Invalid __NEXT_DATA__ JSON: {exc}") from exc
    try:
        chains = payload["props"]["pageProps"]["chains"]
    except (KeyError, TypeError) as exc:
        raise ScrapeError("chains array missing from __NEXT_DATA__") from exc
    if not isinstance(chains, list):
        raise ScrapeError("chains is not a list")
    return chains


def normalize_chain(raw: dict[str, Any]) -> dict[str, Any]:
    """Pick the columns shown in the site's table and flatten nested fields."""
    name = raw.get("name") or ""
    chain_assets = raw.get("chainAssets") or {}
    return {
        "name": name,
        "slug": slugify(name),
        "symbol": raw.get("symbol"),
        "protocols": raw.get("protocols"),
        "tvl": raw.get("tvl"),
        "change_1d": raw.get("change_1d"),
        "change_7d": raw.get("change_7d"),
        "change_1m": raw.get("change_1m"),
        "bridgedTvl": raw.get("bridgedTvl"),
        "stablesMcap": raw.get("stablesMcap"),
        "dexVolume24h": raw.get("dexVolume24h"),
        "fees24h": raw.get("fees24h"),
        "revenue24h": raw.get("revenue24h"),
        "appRevenue24h": raw.get("appRevenue24h"),
        "activeUsers24h": raw.get("activeUsers24h"),
        "mcap": raw.get("mcap"),
        "mcaptvl": raw.get("mcaptvl"),
        "chainAssetsTotal": (chain_assets.get("total") or {}).get("total"),
        "deprecated": bool(raw.get("deprecated")),
    }


def parse_chains_html(html: str) -> list[dict[str, Any]]:
    """Parse the full normalized chain array out of the HTML document."""
    return [normalize_chain(raw) for raw in extract_raw_chains(html)]


# --------------------------------------------------------------------------- #
# Network fetch + tiny in-process TTL cache
# --------------------------------------------------------------------------- #
class _ChainCache:
    def __init__(self) -> None:
        self._data: list[dict[str, Any]] | None = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    def get(self, ttl: float) -> list[dict[str, Any]] | None:
        if self._data is not None and time.monotonic() < self._expires_at:
            return self._data
        return None

    def set(self, data: list[dict[str, Any]], ttl: float) -> None:
        self._data = data
        self._expires_at = time.monotonic() + ttl

    def clear(self) -> None:
        self._data = None
        self._expires_at = 0.0


_cache = _ChainCache()


async def fetch_chains_html(
    *,
    url: str = CHAINS_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = 5,
    backoff: float = 0.4,
    client: httpx.AsyncClient | None = None,
) -> str:
    """GET the chains page and return its HTML.

    Transient network errors (connection reset, proxy hiccups, timeouts) are
    retried ``retries`` times with linear backoff. ``client`` can be injected
    for tests; it disables internal retries and closing of the client.
    """
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        owns_client = client is None
        http_client = client
        if http_client is None:
            http_client = httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers)
        try:
            resp = await http_client.get(url)
            if resp.status_code != 200:
                raise ScrapeError(f"Unexpected status {resp.status_code} from {url}")
            return resp.text
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(backoff * (attempt + 1))
        finally:
            if owns_client:
                await http_client.aclose()
    raise ScrapeError(f"Failed to fetch {url} after {retries + 1} attempts: {last_exc!r}") from last_exc


async def fetch_chains(
    *,
    include_empty: bool = True,
    include_deprecated: bool = True,
    refresh: bool = False,
    ttl: float = DEFAULT_TTL_SECONDS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """Return the DefiLlama chain rankings as a list of normalized dicts.

    Results are cached in-process for ``ttl`` seconds. Pass ``refresh=True`` to
    bypass the cache. Concurrency is deduplicated with a lock so bursting
    requests trigger a single upstream fetch.
    """
    if not refresh:
        cached = _cache.get(ttl)
        if cached is not None:
            return _filter(cached, include_empty, include_deprecated)

    async with _cache._lock:
        if not refresh:
            cached = _cache.get(ttl)
            if cached is not None:
                return _filter(cached, include_empty, include_deprecated)

        html = await fetch_chains_html(timeout=timeout)
        rows = parse_chains_html(html)
        _cache.set(rows, ttl)
        return _filter(rows, include_empty, include_deprecated)


def _filter(
    rows: list[dict[str, Any]],
    include_empty: bool,
    include_deprecated: bool,
) -> list[dict[str, Any]]:
    out = rows
    if not include_empty:
        out = [r for r in out if r.get("tvl") is not None]
    if not include_deprecated:
        out = [r for r in out if not r.get("deprecated")]
    # Return copies so callers (e.g. list slicing) cannot mutate the cache.
    return [dict(r) for r in out]
