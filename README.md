# AI Liquidation & Short-Squeeze Intelligence Platform

**Real-Time Multi-Exchange Derivatives Telemetry, Six-Condition Short-Squeeze Validation & Walk-Forward Optimization Platform**

A read-only market intelligence and quantitative research platform monitoring buying/selling pressure, L2 order-book imbalance, Open Interest dynamics, funding skew, forced liquidation streams, and six-condition short-squeeze setups across **Binance Futures**, **Bybit V5**, and **OKX V5**.

> **Compliance & Methodology Notice:** This platform is strictly read-only for market analytics and research. It **never** executes trades, connects to private exchange accounts, requires exchange API keys, or guarantees price direction. Missing or restricted exchange feeds remain labeled `UNAVAILABLE` / `UNKNOWN` rather than being fabricated.

---

## Key Capabilities

1. **Live Multi-Factor Pressure Engine (`BUYING / SELLING / NEUTRAL`)**
   - Weighted evaluation across taker volume dominance, taker long/short ratio, order-book imbalance, multi-window price momentum (`15m` / `1h` / `24h`), Open Interest changes, funding rate skew, and liquidation flow.
   - Enforces `NEUTRAL` when cross-indicator disagreement exceeds threshold rather than forcing directional bias.

2. **Six-Condition Short-Squeeze Detection & Centralized Validation (`validation.py`)**
   - Strictly requires **all six independent conditions** (`TRUE` — never `UNKNOWN` or `INSUFFICIENT_DATA`) plus `signal_strength >= approved_threshold` (baseline `65/100`):
     1. **High Negative Funding Rate** (`< -0.0300%` 8h mean)
     2. **Bullish Price Movement** (`> +1.50%` 24h)
     3. **Volume Spike** (`> 1.50x` baseline)
     4. **Order Book Buy Pressure** (`> 58.0%` top-20 bid share)
     5. **Short Liquidation Dominance** (`> 60%` short forced liquidations)
     6. **Open Interest Change** (`> +2.00%` over lookback window)
   - Enforces cooldown-based deduplication, active/invalidated lifecycle tracking, and separate **Long Entry Confirmation** risk checks.

3. **Multi-Exchange Connectors & Public WebSocket Liquidation Streams**
   - Concurrent async REST adapters for **Binance Futures** (`fapi.binance.com`), **Bybit V5** (`api.bybit.com/v5`), and **OKX V5** (`www.okx.com/api/v5`) with rate limiting, retries, and circuit-breaker fault isolation (`app/exchanges/base.py`).
   - Real-time unauthenticated public WebSocket liquidation listeners (`app/collectors/liquidation_stream.py`) for Binance (`wss://fstream.binance.com/ws/!forceOrder@arr`) and Bybit (`wss://stream.bybit.com/v5/public/linear`).

4. **Canonical Historical 60-Minute Outcome Evaluator & Backfill (`outcome_evaluator.py`)**
   - UTC-normalized chronological evaluation (`+5m`, `+15m`, `+30m`, `+60m`, `MFE`, `MAE`) with strict look-ahead prevention:
     - Uses candle `close_time = open_time + 15m` for historical reconstructed 15m bars (`legacy_open_ts_shifted_to_close`).
     - Excludes unclosed candles and keeps `outcome_5m_pct = NULL` on 15m-reconstructed bars (no synthetic 5m interpolation).
     - Distinguishes `EVALUATED`, `PENDING_FORWARD_DATA`, `INSUFFICIENT_CANDLE_COVERAGE`, and `INVALID_TIMESTAMP`.
     - Provides idempotent transactional backfill + dry-run mode (`POST /api/v1/optimization/backfill`).

5. **Walk-Forward Optimization Center & Configuration Governance (`parameter_optimizer.py`)**
   - 8-phase pipeline: Historical Audit -> Public Bar Reconstruction -> Individual 6-Condition Sweeps -> Joint 6-Condition Optimization -> Weight Discovery -> Downstream Threshold Backtest -> Chronological Walk-Forward OOS Validation (`precision >= 0.55`, `FPR <= 0.45`) -> Comparison & Governance.
   - Strict governance separation: **Current Live Value**, **Best Historical Research Candidate**, **Approved Recommended Value**, and **Approval Status**. Requires `>= 20` evaluated complete 6/6 setups; **never** auto-applies live parameters without explicit approval (`POST /api/v1/optimization/approve` / `rollback`).

6. **Interactive React + TradingView Dashboard**
   - Dedicated charts (`lightweight-charts`, `recharts`), top-20 Order Book heatmap, Liquidation Integrity feed, Signal Validation & History filters with CSV export, Optimization Center diagnostics, Data Health monitor, and a zero-cost rule-based AI Market Copilot (`POST /api/v1/ai/explain`).

---

## Project Structure

```text
LIQ & SSD/
├── .env.example                 # Root environment template (placeholders only)
├── .gitignore                   # Excludes .env, SQLite DBs, venv, node_modules, dist, logs
├── README.md                    # Documentation
├── docker-compose.yml           # Local multi-container setup (backend + nginx frontend)
├── render.yaml                  # Render Blueprint (PostgreSQL + FastAPI API + Static Dashboard)
├── backend/
│   ├── Dockerfile               # Python 3.11 FastAPI container
│   ├── requirements.txt         # Python dependencies
│   ├── .env.example             # Backend environment template
│   ├── app/
│   │   ├── main.py              # FastAPI app, lifespan, CORS, router mounting
│   │   ├── api/routes.py        # 30 REST endpoints (/api/v1/*), /health, WS /ws/market
│   │   ├── core/                # Pydantic settings (config.py), logging_config.py
│   │   ├── database/session.py  # Async SQLAlchemy engine & safe column migrations
│   │   ├── models/models.py     # ORM tables (MarketSnapshot, CandleHistory, Signals, Observations, Config)
│   │   ├── schemas/schemas.py   # Pydantic response/request schemas
│   │   ├── exchanges/           # base.py, binance.py, bybit.py, okx.py
│   │   ├── collectors/          # market_collector.py, liquidation_stream.py
│   │   ├── analytics/           # pressure.py, squeeze.py, validation.py, outcome_evaluator.py,
│   │   │                        # backtesting.py, parameter_optimizer.py, signals.py, ml_experimental.py
│   │   ├── ai/assistant.py      # Grounded rule-based AI explainer
│   │   └── services/            # cache_service.py, websocket_manager.py
│   └── tests/                   # 65 automated pytest tests across 6 test modules
└── frontend/
    ├── Dockerfile               # Multi-stage Node 20 build -> Nginx 1.27 static + proxy
    ├── nginx.conf               # Reverse proxy for /api/, /health, /ws/
    ├── package.json             # React 18, TypeScript 5, Vite 6, Tailwind v4 dependencies
    ├── vite.config.ts           # Vite dev proxy -> localhost:8000
    └── src/
        ├── main.tsx / App.tsx   # Entry points
        ├── pages/Dashboard.tsx  # Main multi-panel dashboard & tab navigation
        ├── components/          # Charts, SqueezePanel, OptimizationCenter, DataHealth, etc.
        ├── hooks/               # useApi, useMarketData, useWebSocket
        ├── services/            # api.ts (Axios), websocket.ts (reconnect + heartbeat)
        └── types/index.ts       # Shared TypeScript interfaces
```

---

## Tech Stack

| Layer | Technologies |
|-------|-------------|
| **Frontend** | React 18, TypeScript 5, Vite 6, Tailwind CSS v4, TradingView Lightweight Charts v4, Recharts, Lucide Icons, Axios |
| **Backend** | Python 3.11+ (tested on 3.14), FastAPI, Pydantic v2, AsyncIO, aiohttp, SQLAlchemy 2 Async, Pandas, NumPy, scikit-learn |
| **Database** | SQLite (`aiosqlite`) for local dev; PostgreSQL (`asyncpg`) for Render/production (`DATABASE_URL` auto-normalized) |
| **Deployment** | Docker Compose (`nginx:1.27-alpine` + `python:3.11-slim`), Render Blueprint (`render.yaml`) |

---

## Local Development Setup

### Prerequisites
- Python `3.11+`
- Node.js `20+` and `npm`

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
# Copy .env.example -> .env and adjust if needed
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
API docs: `http://localhost:8000/docs` | Health: `http://localhost:8000/health`

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```
Dashboard: `http://localhost:5173` (Vite proxies `/api/*`, `/health`, and `/ws/*` to `http://localhost:8000`).

### 3. Tests & Production Build
```bash
# Backend unit & integration tests (65 tests)
cd backend
python -m pytest tests/ -v --tb=short

# Frontend TypeScript check & Vite production bundle
cd frontend
npm run build
```

---

## Key API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/health` | Service status, active WebSockets, exchange health |
| `GET` | `/api/v1/overview` | Multi-coin live prices, OI, funding, pressure summary |
| `GET` | `/api/v1/markets`, `/orderbook`, `/klines` | Venue quotes, L2 depth, OHLCV candles |
| `GET` | `/api/v1/open-interest`, `/funding`, `/liquidations` | Derivatives positioning & separated liquidation telemetry |
| `GET` | `/api/v1/analytics/pressure`, `/analytics/squeeze`, `/analytics/ml-status` | Pressure score, 6-condition squeeze check, ML guard |
| `GET` | `/api/v1/validation/status`, `/events`, `/audit` | 6/6 centralized validation lifecycle & audit trail |
| `GET/POST` | `/api/v1/optimization/report`, `/run`, `/reconstruct`, `/backfill` | Full 8-phase optimizer, reconstruction & 60m outcome backfill |
| `GET/POST` | `/api/v1/optimization/config`, `/approve`, `/rollback` | Versioned parameter governance (`baseline-v1.0` default) |
| `GET` | `/api/v1/signals`, `/signals/history`, `/history`, `/history/export` | Signal feed, filtered audit history & CSV download |
| `POST` | `/api/v1/ai/explain` | Grounded rule-based telemetry explainer |
| `GET` | `/api/v1/data-health` | Per-exchange latency, circuit breakers & WS stream health |
| `WS` | `/ws/market` | Deduplicated live `market_update` broadcasts & `ping`/`pong` |

---

## Known Data Limitations

- **Historical L2 Order-Book & Forced Liquidations:** Public exchange REST APIs do not provide historical Level-2 order-book depth snapshots or complete unauthenticated liquidation histories (Bybit V5 omits public historical liquidations; Binance `/fapi/v1/forceOrders` may return HTTP 401 without private authentication). Real-time coverage comes from live WebSocket streams + live REST snapshots; reconstructed historical bars honestly report `UNAVAILABLE` / partial feed coverage.
- **Regional Exchange Reachability:** Certain server regions (e.g., US cloud hosts on Binance/OKX) may experience HTTP 451 / timeouts on specific exchange domains; each adapter is isolated via circuit breakers so remaining venues stay operational.

---

## License

MIT License — for educational and market research purposes only. Not financial advice.
