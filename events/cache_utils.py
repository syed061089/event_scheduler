from django.core.cache import cache
from django.conf import settings
import redis


CACHE_TTL = 60  # seconds


def calendar_cache_key(user_id, start, end, tz):
    start_s = start or ''
    end_s = end or ''
    tz_s = tz or ''
    return f"calendar:{user_id}:{start_s}:{end_s}:{tz_s}"


def get_calendar_cache(user_id, start, end, tz):
    key = calendar_cache_key(user_id, start, end, tz)
    return cache.get(key)


def set_calendar_cache(user_id, start, end, tz, value, ttl=CACHE_TTL):
    key = calendar_cache_key(user_id, start, end, tz)
    cache.set(key, value, ttl)


def invalidate_calendar_cache_for_user(user_id):
    """Invalidate all calendar cache keys for a given user.

    Prefer using Redis SCAN/KEYS to remove matching keys when a raw
    `REDIS_URL` is configured; otherwise fall back to clearing the
    entire Django cache as a last resort.
    """
    redis_url = getattr(settings, 'REDIS_URL', None)
    if not redis_url:
        return
    try:
        r = redis.from_url(redis_url)
        pattern = f"calendar:{user_id}:*"
        # Use scan_iter for safety on large keyspaces
        keys = list(r.scan_iter(match=pattern))
        if keys:
            r.delete(*keys)
    except Exception:
        # fallback: clear entire cache (not ideal)
        try:
            cache.clear()
        except Exception:
            pass