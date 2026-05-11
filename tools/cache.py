from cachetools import TTLCache, cached
from cachetools.keys import hashkey


def ttl_cache(maxsize: int, ttl_seconds: int):
    """Decorator: in-process TTL cache keyed on positional + keyword args."""
    store = TTLCache(maxsize=maxsize, ttl=ttl_seconds)
    return cached(store, key=lambda *a, **kw: hashkey(*a, *sorted(kw.items())))
