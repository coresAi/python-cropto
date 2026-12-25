"""FastAPI app exposing DefiLlama chain rankings scraped from the HTML page."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from .scraper import ScrapeError, fetch_chains

app = FastAPI(
    title="DefiLlama Chains API",
    version="0.1.0",
    description=(
        "Returns the chain rankings table from https://defillama.com/chains "
        "as a JSON array. Data is scraped from the server-rendered page "
        "(embedded __NEXT_DATA__), no DefiLlama API endpoint is used."
    ),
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


def _cache_ttl() -> float:
    try:
        return float(os.environ.get("CHAINS_CACHE_TTL", "60"))
    except ValueError:
        return 60.0


@app.get("/", tags=["meta"])
async def root() -> dict:
    return {
        "name": "DefiLlama Chains API",
        "endpoints": {
            "GET /chains": "公链排名数组（支持 limit / include_empty / include_deprecated / refresh）",
            "GET /health": "健康检查",
            "GET /docs": "Swagger UI",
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
    """返回公链数据数组（默认全部 613 条，字段与页面表格一致，数值单位为美元）。"""
    try:
        rows = await fetch_chains(
            include_empty=include_empty,
            include_deprecated=include_deprecated,
            refresh=refresh,
            ttl=_cache_ttl(),
        )
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if limit is not None:
        rows = rows[:limit]
    return rows
