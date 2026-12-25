import json

import pytest

from app.scraper import (
    ScrapeError,
    extract_raw_chains,
    normalize_chain,
    parse_chains_html,
    slugify,
)

SAMPLE = [
    {
        "name": "Ethereum",
        "symbol": "ETH",
        "protocols": 2192,
        "tvl": 33416598045,
        "change_1d": 2.39,
        "change_7d": 6.38,
        "change_1m": -6.14,
        "bridgedTvl": 298199117900,
        "stablesMcap": 130690440122.41,
        "dexVolume24h": 1031331251.71,
        "fees24h": 164961,
        "revenue24h": 52198,
        "appRevenue24h": 2573610.85,
        "activeUsers24h": 459351,
        "mcap": 192943896108.56,
        "mcaptvl": 2.62,
        "chainAssets": {"total": {"total": 298199117900}},
        "deprecated": False,
    },
    {
        "name": "Hyperliquid L1",
        "symbol": "HYPE",
        "protocols": 670,
        "tvl": 2351371148,
        "change_1d": None,
        "change_7d": None,
        "change_1m": None,
        "deprecated": True,
    },
    {
        "name": "JMDT",
        "symbol": "JMDT",
        "protocols": 1,
        "tvl": None,
        "chainAssets": None,
        "deprecated": False,
    },
]


def make_html(chains):
    payload = {"props": {"pageProps": {"chains": chains}}}
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(payload)
        + "</script></body></html>"
    )


def test_slugify():
    assert slugify("Ethereum") == "ethereum"
    assert slugify("Hyperliquid L1") == "hyperliquid-l1"
    assert slugify("  X Layer ") == "x-layer"


def test_extract_and_normalize():
    rows = parse_chains_html(make_html(SAMPLE))
    assert len(rows) == 3
    eth = rows[0]
    assert eth["name"] == "Ethereum"
    assert eth["slug"] == "ethereum"
    assert eth["tvl"] == 33416598045
    assert eth["chainAssetsTotal"] == 298199117900
    assert eth["activeUsers24h"] == 459351
    assert eth["deprecated"] is False
    # missing nested chainAssets must not blow up
    assert rows[1]["chainAssetsTotal"] is None
    assert rows[1]["deprecated"] is True
    assert rows[2]["tvl"] is None


def test_missing_next_data_raises():
    with pytest.raises(ScrapeError):
        extract_raw_chains("<html><body>nope</body></html>")


def test_missing_chains_key_raises():
    html = (
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{}}}</script>'
    )
    with pytest.raises(ScrapeError):
        extract_raw_chains(html)


def test_normalize_chain_handles_minimal_dict():
    row = normalize_chain({"name": "Test Chain"})
    assert row["slug"] == "test-chain"
    assert row["tvl"] is None
    assert row["deprecated"] is False
