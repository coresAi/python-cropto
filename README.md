# DefiLlama Chains API

把 <https://defillama.com/chains> 的公链排名表格导出为一个 JSON 接口（FastAPI + uv）。

**不调用 DefiLlama 的任何 API**：页面是 Next.js 服务端渲染的，完整数据内嵌在 HTML 的
`<script id="__NEXT_DATA__">` 里，所以只需一次普通 HTTP GET + 正则取 JSON。

## 快速开始

```bash
uv sync
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

打开 <http://127.0.0.1:8000/docs> 看 Swagger 文档。

## 接口

### `GET /chains`

返回公链数组（按页面排序，即 TVL 降序，默认 613 条）。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `limit` | int | 空 | 只返回前 N 条，1–2000 |
| `include_empty` | bool | `true` | 是否保留 `tvl` 为 `null` 的链 |
| `include_deprecated` | bool | `true` | 是否保留已废弃的链 |
| `refresh` | bool | `false` | 跳过缓存强制重新抓取 |

```bash
curl "http://127.0.0.1:8000/chains?limit=3"
```

```json
[
  {
    "name": "Ethereum",
    "slug": "ethereum",
    "symbol": "ETH",
    "protocols": 2192,
    "tvl": 33416598045,
    "change_1d": 2.3914423544975723,
    "change_7d": 6.378001948443638,
    "change_1m": -6.14379044922447,
    "bridgedTvl": 298199117900,
    "stablesMcap": 130690440122.41455,
    "dexVolume24h": 1031331251.7099998,
    "fees24h": 164961,
    "revenue24h": 52198,
    "appRevenue24h": 2573610.849999999,
    "activeUsers24h": 459351,
    "mcap": 192943896108.5622,
    "mcaptvl": 2.619391297312703,
    "chainAssetsTotal": 298199117900,
    "deprecated": false
  }
]
```

### `GET /health`

```json
{"status": "ok"}
```

## 作为函数使用

```python
import asyncio
from app.scraper import fetch_chains

chains = asyncio.run(fetch_chains())
print(len(chains), chains[0]["name"], chains[0]["tvl"])
```

`fetch_chains` 是 async 函数，内部带 60 秒内存缓存（可用环境变量 `CHAINS_CACHE_TTL` 调整），
并发请求会合并为一次上游抓取。

## 字段说明

数值单位均为美元，涨跌幅是百分数数值（`2.39` 表示 +2.39%）：

`name` `slug` `symbol` `protocols` `tvl` `change_1d` `change_7d` `change_1m`
`bridgedTvl` `stablesMcap` `dexVolume24h` `fees24h` `revenue24h` `appRevenue24h`
`activeUsers24h` `mcap` `mcaptvl` `chainAssetsTotal` `deprecated`

`slug` 由名称小写、空格转 `-` 生成（如 `Hyperliquid L1` → `hyperliquid-l1`），与站内链接一致。

## 测试

```bash
uv run pytest
```

## 部署到 EdgeOne Makers

项目已适配 EdgeOne Makers 的 Python 云函数：

- `cloud-functions/api/index.py`：自包含的 FastAPI 应用（与本地 `app/` 逻辑一致），部署后路由前缀为 `/api`，即线上访问 `/api/chains`、`/api/health`、`/api/docs`
- `cloud-functions/requirements.txt`：云函数依赖 `fastapi`、`httpx`
- `index.html`：简单的数据展示页，直接调用 `/api/chains`

重新部署：

```bash
PAGES_SOURCE=skills edgeone makers deploy -n defillama-chains-api
```

部署后会输出带 `eo_token` 的访问链接（直接访问裸域名会 401，需要带令牌换取会话 Cookie）。

⚠️ **实测限制**：EdgeOne Makers 免费版的运行环境无法访问 `defillama.com`：

- Python 云函数容器没有公网出口（DNS 可解析，但直连报 `Network is unreachable`，`SCF_FRAME_PROXY_PORT` 只是内部调用代理）
- V8 边缘函数可以 `fetch` 外网（`example.com`、`api.llama.fi` 正常），但访问 `defillama.com`、`r.jina.ai` 及常见公共页面代理均 504 超时

因此线上 `/api/chains` 目前会返回 502；`/`、`/api/health`、`/api/docs` 正常。本地 `uv run uvicorn` 不受影响。
要线上出数据，可换到有公网出口的托管（普通 VPS / 容器 / Cloudflare Workers 等），或在 EdgeOne 升级套餐后把函数地域改到能访问该域名的区域。

## 注意

数据来自第三方页面结构，若 DefiLlama 改版（不再使用 `__NEXT_DATA__`），解析会抛
`ScrapeError` 并由接口返回 502。
