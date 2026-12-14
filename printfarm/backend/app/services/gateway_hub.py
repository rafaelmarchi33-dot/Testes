"""Conexões ativas com os M2M Edge Gateways.

O gateway sempre inicia a conexão (WebSocket seguro de saída) — nenhuma porta precisa ser
aberta na rede do cliente. A nuvem envia comandos pelo mesmo canal e aguarda a resposta
correlacionada por ``request_id``.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from dataclasses import dataclass, field

from fastapi import WebSocket

log = logging.getLogger("m2m.hub")


class GatewayUnavailable(Exception):
    pass


@dataclass
class GatewayConn:
    gateway_id: str
    organization_id: str
    ws: WebSocket
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class GatewayHub:
    def __init__(self):
        self.conns: dict[str, GatewayConn] = {}
        self.pending: dict[str, asyncio.Future] = {}

    def is_connected(self, gateway_id: str | None) -> bool:
        return bool(gateway_id) and gateway_id in self.conns

    def register(self, conn: GatewayConn):
        old = self.conns.get(conn.gateway_id)
        self.conns[conn.gateway_id] = conn
        return old

    def unregister(self, gateway_id: str, conn: GatewayConn):
        if self.conns.get(gateway_id) is conn:
            del self.conns[gateway_id]

    async def send(self, gateway_id: str, msg: dict):
        conn = self.conns.get(gateway_id)
        if conn is None:
            raise GatewayUnavailable("Gateway desconectado")
        async with conn.send_lock:
            await conn.ws.send_json(msg)

    async def request(self, gateway_id: str, msg: dict, timeout: float = 30.0) -> dict:
        request_id = msg.setdefault("request_id", secrets.token_hex(8))
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = fut
        try:
            await self.send(gateway_id, msg)
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(request_id, None)

    def resolve(self, request_id: str | None, payload: dict) -> bool:
        fut = self.pending.get(request_id or "")
        if fut and not fut.done():
            fut.set_result(payload)
            return True
        return False


hub = GatewayHub()
