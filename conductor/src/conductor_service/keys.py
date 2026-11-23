"""Typed application keys (aiohttp web.AppKey) for the shared objects."""

from __future__ import annotations

from aiohttp import web

from conductor_service.config import Config
from conductor_service.presence import ServicePresence
from conductor_service.ratelimit import RateLimiter
from conductor_service.store import Store

KEY_CONFIG = web.AppKey("config", Config)
KEY_STORE = web.AppKey("store", Store)
KEY_RATE_LIMITER = web.AppKey("rate_limiter", RateLimiter)
KEY_PRESENCE = web.AppKey("presence", ServicePresence)
