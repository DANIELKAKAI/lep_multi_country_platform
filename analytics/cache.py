from django.conf import settings
from django.core.cache import cache


def _version_key(country_id: int) -> str:
    return f"stats-version:{country_id}"


def bump(country_id: int) -> None:
    key = _version_key(country_id)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 2, timeout=None)


def stats_key(country_ids: list[int]) -> str:
    versions = cache.get_many([_version_key(cid) for cid in country_ids])
    parts = [f"{cid}v{versions.get(_version_key(cid), 1)}" for cid in sorted(country_ids)]
    return "stats:" + ",".join(parts)


def get_or_compute(country_ids: list[int], compute):
    ttl = settings.DASHBOARD_CACHE_SECONDS
    if ttl <= 0:
        return compute()
    key = stats_key(country_ids)
    value = cache.get(key)
    if value is None:
        value = compute()
        cache.set(key, value, ttl)
    return value
