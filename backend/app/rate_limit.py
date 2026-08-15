"""
Shared slowapi Limiter instance. Phase 1 requirement: rate limiting on the
three most brute-force-able endpoints (login, register, forgot-password).
Keyed by client IP; generous defaults (see config.py) so normal use and
local development aren't disrupted — see docs/CONFIGURATION.md to tune.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings

limiter = Limiter(key_func=get_remote_address, enabled=settings.rate_limit_enabled)
