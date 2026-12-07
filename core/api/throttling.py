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


class ThrottleBeforePermissionsMixin:
    """Run throttles *before* permission checks.

    DRF authenticates and checks permissions before throttling, so requests
    with missing or forged credentials are rejected with 401 without ever
    touching the anonymous throttle - an attacker spraying stolen/forged
    tokens would never be rate limited. This mixin:

    * counts failed authentication attempts against the client IP, and
    * checks throttles before permissions (flag prevents double counting).
    """

    def perform_authentication(self, request):
        try:
            super().perform_authentication(request)
        except exceptions.AuthenticationFailed:
            throttle = AnonRateThrottle()
            if not throttle.allow_request(request, self):
                raise exceptions.Throttled(throttle.wait()) from None
            raise

    def check_permissions(self, request):
        self.check_throttles(request)
        request._lep_throttled_checked = True
        super().check_permissions(request)

    def check_throttles(self, request):
        if getattr(request, "_lep_throttled_checked", False):
            return
        super().check_throttles(request)