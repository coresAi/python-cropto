"""EdgeOne Makers Python Cloud Function (FastAPI / ASGI).

Self-contained single file: exposes the DefiLlama chain rankings:
    GET /api/chains  -> JSON array (same as local FastAPI app)
    GET /api/health  -> {"status": "ok"}

Data is scraped from the server-rendered https://defillama.com/chains page
(embedded __NEXT_DATA__ JSON); no DefiLlama API endpoint is used.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

CHAINS_URL = "https://defillama.com/chains"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
CACHE_TTL_SECONDS = 60.0
# Keep the whole fetch well under the Makers gateway timeout (~30s).
REQUEST_TIMEOUT_SECONDS = 7.0

_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.DOTALL,
)


class ScrapeError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def slugify(name: str) -> str:
    return "-".join(name.strip().lower().split())


def extract_raw_chains(html: str) -> list[dict[str, Any]]:
    match = _NEXT_DATA_RE.search(html)
    if not match:
        raise ScrapeError("Could not find __NEXT_DATA__ in page HTML")
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ScrapeError(f"Invalid __NEXT_DATA__ JSON: {exc}") from exc
    try:
        chains = payload["props"]["pageProps"]["chains"]
    except (KeyError, TypeError) as exc:
        raise ScrapeError("chains array missing from __NEXT_DATA__") from exc
    if not isinstance(chains, list):
        raise ScrapeError("chains is not a list")
    return chains


def normalize_chain(raw: dict[str, Any]) -> dict[str, Any]:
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
    return [normalize_chain(raw) for raw in extract_raw_chains(html)]


# --------------------------------------------------------------------------- #
# Fetch + in-process TTL cache
# --------------------------------------------------------------------------- #
class _ChainCache:
    def __init__(self) -> None:
        self._data: list[dict[str, Any]] | None = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    def get(self) -> list[dict[str, Any]] | None:
        if self._data is not None and time.monotonic() < self._expires_at:
            return self._data
        return None

    def set(self, data: list[dict[str, Any]]) -> None:
        self._data = data
        self._expires_at = time.monotonic() + CACHE_TTL_SECONDS


_cache = _ChainCache()


async def fetch_chains_html() -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    # Try direct egress first (ignore any proxy env vars), then proxy-aware,
    # then one last short direct attempt. Worst case < gateway timeout.
    attempts = [
        {"trust_env": False, "timeout": REQUEST_TIMEOUT_SECONDS},
        {"trust_env": True, "timeout": REQUEST_TIMEOUT_SECONDS},
        {"trust_env": False, "timeout": 5.0},
    ]
    errors: list[str] = []
    for i, opts in enumerate(attempts):
        timeout = opts["timeout"]
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=min(4.0, timeout)),
                follow_redirects=True,
                headers=headers,
                trust_env=opts["trust_env"],
            ) as client:
                resp = await client.get(CHAINS_URL)
            if resp.status_code != 200:
                errors.append(f"status {resp.status_code}")
                continue
            return resp.text
        except Exception as exc:  # noqa: BLE001 - report every failure mode
            errors.append(f"{type(exc).__name__}: {exc}")
            if i < len(attempts) - 1:
                await asyncio.sleep(0.3)
    raise ScrapeError(f"Failed to fetch {CHAINS_URL}: " + " | ".join(errors))


def _filter(rows: list[dict[str, Any]], include_empty: bool, include_deprecated: bool) -> list[dict[str, Any]]:
    out = rows
    if not include_empty:
        out = [r for r in out if r.get("tvl") is not None]
    if not include_deprecated:
        out = [r for r in out if not r.get("deprecated")]
    return [dict(r) for r in out]


async def fetch_chains(
    *,
    include_empty: bool = True,
    include_deprecated: bool = True,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    if not refresh:
        cached = _cache.get()
        if cached is not None:
            return _filter(cached, include_empty, include_deprecated)

    async with _cache._lock:
        if not refresh:
            cached = _cache.get()
            if cached is not None:
                return _filter(cached, include_empty, include_deprecated)
        html = await fetch_chains_html()
        rows = parse_chains_html(html)
        _cache.set(rows)
        return _filter(rows, include_empty, include_deprecated)


# --------------------------------------------------------------------------- #
# FastAPI app
# --------------------------------------------------------------------------- #
app = FastAPI(
    title="DefiLlama Chains API",
    version="0.1.0",
    description="Returns the chain rankings table from https://defillama.com/chains as a JSON array (page scrape, no DefiLlama API).",
)


class Chain(BaseModel):
    name: str
    slug: str
    symbol: str | None = None
    protocols: int | None = None
    tvl: float | None = None
    change_1d: float | None = None
    change_7d: float | None = None
    change_1m: float | None = None
    bridgedTvl: float | None = None
    stablesMcap: float | None = None
    dexVolume24h: float | None = None
    fees24h: float | None = None
    revenue24h: float | None = None
    appRevenue24h: float | None = None
    activeUsers24h: int | None = None
    mcap: float | None = None
    mcaptvl: float | None = None
    chainAssetsTotal: float | None = None
    deprecated: bool = False


@app.get("/", tags=["meta"])
async def root() -> dict:
    return {
        "name": "DefiLlama Chains API",
        "endpoints": {
            "GET /api/chains": "公链排名数组（支持 limit / include_empty / include_deprecated / refresh）",
            "GET /api/health": "健康检查",
            "GET /api/docs": "Swagger UI",
        },
    }


@app.get("/health", tags=["meta"])
async def health() -> dict:
    return {"status": "ok"}


@app.get("/chains", response_model=list[Chain], tags=["chains"])
async def get_chains(
    limit: int | None = Query(None, ge=1, le=2000, description="只返回前 N 条（按页面排序，即 TVL 降序）"),
    include_empty: bool = Query(True, description="是否保留 tvl 为 null 的链"),
    include_deprecated: bool = Query(True, description="是否保留 deprecated 的链"),
    refresh: bool = Query(False, description="跳过缓存，强制重新抓取页面"),
) -> list[dict]:
    try:
        rows = await fetch_chains(
            include_empty=include_empty,
            include_deprecated=include_deprecated,
            refresh=refresh,
        )
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if limit is not None:
        rows = rows[:limit]
    return rows
