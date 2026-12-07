"""Rate limiting policies.

Layered approach (see API.md "Rate limiting"):

* ``anon``            - unauthenticated callers, keyed by client IP.
* ``user_burst``      - short window per authenticated user (stops scripted floods).
* ``user_sustained``  - daily ceiling per user (stops slow bulk scraping).
* ``auth``            - login / token endpoints, keyed by IP (credential stuffing).
* ``record_write``    - record creation / transitions per user.

Counters live in the default cache, which must be Redis in any multi-process
deployment so all workers share the same counters.
"""
from rest_framework import exceptions
from rest_framework.throttling import AnonRateThrottle, ScopedRateThrottle, SimpleRateThrottle, UserRateThrottle


class BurstUserRateThrottle(UserRateThrottle):
    scope = "user_burst"


class SustainedUserRateThrottle(UserRateThrottle):
    scope = "user_sustained"


class AuthRateThrottle(SimpleRateThrottle):
    """Throttle authentication attempts by client IP regardless of auth state."""

    scope = "auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class RecordWriteThrottle(ScopedRateThrottle):
    """Applied only to unsafe methods on record endpoints."""

    def allow_request(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        return super().allow_request(request, view)



