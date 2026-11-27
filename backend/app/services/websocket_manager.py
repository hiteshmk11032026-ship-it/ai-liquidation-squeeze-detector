"""WebSocket connection tracking, deduplicated broadcasts, and cleanup."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional, Set

from fastapi import WebSocket

from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class WebSocketManager:
    """Manages active WebSocket clients and controlled periodic broadcasts."""

    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self._running = False
        self._task: Optional[asyncio.Task[None]] = None
        self._last_payload_hash: Optional[str] = None
        self._payload_provider: Optional[Callable[[], Dict[str, Any]]] = None

    @property
    def active_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)
        logger.info("WebSocket client connected (total=%d)", len(self._connections))

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)
        logger.info("WebSocket client disconnected (total=%d)", len(self._connections))

    async def send_personal(self, websocket: WebSocket, message: Dict[str, Any]) -> None:
        try:
            await websocket.send_text(json.dumps(message, default=str))
        except Exception as exc:
            logger.debug("Failed personal WebSocket send: %s", exc)
            await self.disconnect(websocket)

    async def broadcast(self, message: Dict[str, Any], deduplicate: bool = True) -> int:
        """Broadcast JSON payload to all active clients; cleans up dead sockets."""
        if not self._connections:
            return 0

        serialized = json.dumps(message, default=str, sort_keys=True)
        if deduplicate and serialized == self._last_payload_hash:
            return 0
        self._last_payload_hash = serialized

        async with self._lock:
            targets = list(self._connections)

        sent = 0
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_text(serialized)
                sent += 1
            except Exception as exc:
                logger.debug("WebSocket send error, pruning client: %s", exc)
                dead.append(ws)

        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)

        return sent

    def set_payload_provider(self, provider: Callable[[], Dict[str, Any]]) -> None:
        self._payload_provider = provider

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._broadcast_loop())
        logger.info(
            "WebSocket broadcast loop started (interval=%ds)",
            settings.WS_BROADCAST_INTERVAL,
        )

    async def _broadcast_loop(self) -> None:
        while self._running:
            try:
                if self._connections and self._payload_provider is not None:
                    payload = self._payload_provider()
                    if payload:
                        message = {
                            "type": "market_update",
                            "data": payload,
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                        await self.broadcast(message, deduplicate=True)
            except Exception as exc:
                logger.error("WebSocket broadcast loop error: %s", exc)
            await asyncio.sleep(settings.WS_BROADCAST_INTERVAL)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        async with self._lock:
            clients = list(self._connections)
            self._connections.clear()

        for ws in clients:
            try:
                await ws.close()
            except Exception:
                pass
        logger.info("WebSocket manager stopped")


ws_manager = WebSocketManager()
