import asyncio
import json
import structlog
from typing import AsyncGenerator
import websockets

logger = structlog.get_logger(__name__)

async def connect_and_stream(url: str) -> AsyncGenerator[dict, None]:
    """Connect to the WebSocket URL and yield parsed MetricsSnapshot dicts."""
    while True:
        try:
            async with websockets.connect(url) as websocket:
                logger.info("websocket_connected", url=url)
                while True:
                    data = await websocket.recv()
                    try:
                        snapshot = json.loads(data)
                        yield snapshot
                    except json.JSONDecodeError:
                        logger.error("websocket_json_parse_error")
        except websockets.exceptions.ConnectionClosed:
            logger.warning("websocket_disconnected", action="reconnecting_in_3s")
            await asyncio.sleep(3)
        except Exception as e:
            logger.error("websocket_connection_error", error=str(e), action="reconnecting_in_3s")
            await asyncio.sleep(3)
