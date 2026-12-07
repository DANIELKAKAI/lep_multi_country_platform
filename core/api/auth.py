"""JWT endpoints with brute-force protection."""
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenBlacklistView, TokenObtainPairView, TokenRefreshView

from .throttling import AuthRateThrottle


@extend_schema(tags=["Auth"])
class LoginView(TokenObtainPairView):
    """Exchange username/password for an access + refresh token pair."""

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]


@extend_schema(tags=["Auth"])
class RefreshView(TokenRefreshView):
    """Rotate a refresh token (the old one is blacklisted)."""

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]


@extend_schema(tags=["Auth"])
class LogoutView(TokenBlacklistView):
    """Revoke a refresh token."""

    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]
