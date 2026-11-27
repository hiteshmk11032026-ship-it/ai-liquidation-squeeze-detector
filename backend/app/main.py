"""FastAPI application entry point with lifecycle management, CORS, and error handlers."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.routes import build_ws_snapshot_payload, router
from app.collectors.market_collector import market_collector
from app.core.config import settings
from app.core.logging_config import get_logger, setup_logging
from app.database.session import close_db, init_db
from app.services.websocket_manager import ws_manager

setup_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup and shutdown hooks."""
    logger.info("Starting AI Crypto Liquidation & Short-Squeeze Intelligence Backend")
    await init_db()
    ws_manager.set_payload_provider(build_ws_snapshot_payload)
    await market_collector.start(warm_up=True)
    await ws_manager.start()
    try:
        yield
    finally:
        logger.info("Shutting down backend services...")
        await ws_manager.stop()
        await market_collector.stop()
        await close_db()
        logger.info("Shutdown complete")


app = FastAPI(
    title="AI Crypto Liquidation & Short-Squeeze Intelligence API",
    description=(
        "Read-only multi-exchange derivatives analytics API monitoring buying/selling pressure, "
        "liquidation activity, and short-squeeze structural conditions across Binance Futures, Bybit, and OKX."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "status_code": exc.status_code},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "status_code": 500},
    )


@app.get("/", include_in_schema=False)
async def root_redirect() -> RedirectResponse:
    return RedirectResponse(url="/docs")


app.include_router(router)
