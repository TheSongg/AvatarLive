"""WebSocket client for the external jwwsjlm/douyinLive service."""
from __future__ import annotations
import asyncio, json, logging, time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse
from websockets.asyncio.client import connect
LOG = logging.getLogger('avatarlive.douyinlive')

class DouyinLiveConnector:
    def __init__(self, endpoint: str, live_id: str, api_key: str, on_message: Callable[[dict[str, Any]], Awaitable[None]], on_status: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self.endpoint_template, self.live_id, self.api_key = endpoint, live_id, api_key
        self.on_message, self.on_status = on_message, on_status
        self.enabled = bool(endpoint and live_id)
        self.task: asyncio.Task | None = None
        self._closed = self._connected = False
        self._live_status, self._last_error = 'unknown', None
        self._last_message_at, self._reconnects = None, 0
        parsed = urlparse(endpoint.replace('{live_id}', live_id)) if endpoint else None
        self._valid = bool(parsed and parsed.scheme in {'ws', 'wss'} and parsed.netloc)
        if self.enabled and not self._valid: self._last_error = 'DOUYINLIVE_WS_URL must be a valid ws:// or wss:// URL'
    def _url(self) -> str: return self.endpoint_template.replace('{live_id}', self.live_id)
    def status(self) -> dict[str, Any]:
        return {'platform':'douyin','enabled':self.enabled,'configured':self.enabled and self._valid,
                'connected':self._connected,'status':'connected' if self._connected else ('error' if self._last_error else ('reconnecting' if self.enabled else 'not_configured')),
                'live_status':self._live_status,'live_id':self.live_id or None,'last_message_at':self._last_message_at,
                'last_error':self._last_error,'reconnects':self._reconnects}
    async def _publish(self) -> None:
        try: await self.on_status(self.status())
        except Exception: LOG.exception('Could not publish DouyinLive status')
    async def run(self) -> None:
        if not self._valid: await self._publish(); return
        delay = 1.0
        while not self._closed:
            try:
                headers = {'Authorization': f'Bearer {self.api_key}'} if self.api_key else None
                async with connect(self._url(), additional_headers=headers, open_timeout=10, close_timeout=5, ping_interval=20, ping_timeout=20, max_size=2*1024*1024) as ws:
                    self._connected, self._last_error, delay = True, None, 1.0
                    await self._publish()
                    async for raw in ws:
                        if not isinstance(raw, str): continue
                        self._last_message_at = time.time()
                        try: payload = json.loads(raw)
                        except json.JSONDecodeError: continue
                        if not isinstance(payload, dict): continue
                        if payload.get('type') == 'system' and payload.get('event') == 'live_status':
                            self._live_status = str(payload.get('status', 'unknown'))
                            await self._publish()
                        else: await self.on_message(payload)
                if not self._closed: raise ConnectionError('DouyinLive WebSocket closed')
            except asyncio.CancelledError: raise
            except Exception as exc:
                self._connected, self._last_error = False, str(exc)[:300]
                self._reconnects += 1
                await self._publish()
                LOG.warning('DouyinLive connection failed; retrying in %.1fs: %s', delay, exc)
                await asyncio.sleep(delay); delay = min(delay*2, 30.0)
            finally:
                self._connected = False
                if not self._closed: await self._publish()
    async def close(self) -> None: self._closed = True
