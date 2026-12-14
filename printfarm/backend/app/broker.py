"""Barramento de eventos em tempo real.

Eventos são publicados por organização e entregues aos navegadores conectados via WebSocket.
Com Redis configurado, o Pub/Sub distribui entre várias instâncias da API; sem Redis,
funciona em memória (uma instância). Falhas no Redis degradam para o modo local.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import defaultdict

from .config import get_settings

log = logging.getLogger("m2m.broker")

_redis = None
_redis_checked = False


def redis_client():
    global _redis, _redis_checked
    if _redis_checked:
        return _redis
    _redis_checked = True
    url = get_settings().redis_url
    if not url or get_settings().environment == "test":
        return None
    try:
        import redis

        client = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
        client.ping()
        _redis = client
        log.info("Redis conectado")
    except Exception as exc:  # pragma: no cover - depende de infraestrutura
        log.warning("Redis indisponível (%s); usando modo local", exc)
        _redis = None
    return _redis


class Broker:
    def __init__(self):
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._listener_started = False

    def bind_loop(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop
        r = redis_client()
        if r is not None and not self._listener_started:
            self._listener_started = True
            threading.Thread(target=self._redis_listener, daemon=True).start()

    def subscribe(self, org_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        with self._lock:
            self._subs[org_id].add(q)
        return q

    def unsubscribe(self, org_id: str, q: asyncio.Queue):
        with self._lock:
            self._subs[org_id].discard(q)

    def publish(self, org_id: str, event: str, data: dict):
        msg = {"event": event, "data": data}
        r = redis_client()
        if r is not None:
            try:
                r.publish(f"m2m:org:{org_id}", json.dumps(msg, default=str))
                return
            except Exception:  # pragma: no cover
                pass
        self._deliver_local(org_id, msg)

    def _deliver_local(self, org_id: str, msg: dict):
        with self._lock:
            queues = list(self._subs.get(org_id, ()))
        for q in queues:
            if self._loop and self._loop.is_running():
                try:
                    running = asyncio.get_running_loop()
                except RuntimeError:
                    running = None
                if running is self._loop:
                    self._put(q, msg)
                else:
                    self._loop.call_soon_threadsafe(self._put, q, msg)
            else:
                self._put(q, msg)

    @staticmethod
    def _put(q: asyncio.Queue, msg: dict):
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:
            pass

    def _redis_listener(self):  # pragma: no cover - depende de Redis
        r = redis_client()
        ps = r.pubsub()
        ps.psubscribe("m2m:org:*")
        for item in ps.listen():
            if item.get("type") != "pmessage":
                continue
            try:
                org_id = item["channel"].decode().split(":", 2)[2]
                self._deliver_local(org_id, json.loads(item["data"]))
            except Exception as exc:
                log.warning("mensagem Redis inválida: %s", exc)


broker = Broker()
