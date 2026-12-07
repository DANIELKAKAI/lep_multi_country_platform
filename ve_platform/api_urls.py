"""Versioned API surface. A breaking change ships as /api/v2/ alongside v1."""
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import SimpleRouter

from accounts.api import MeView, UserViewSet
from analytics.api import ConsolidatedDashboardView
from core.api.auth import LoginView, LogoutView, RefreshView
from countries.api import CountryViewSet
from records.api import OperationalRecordViewSet

router = SimpleRouter()
router.register("countries", CountryViewSet, basename="country")
router.register("records", OperationalRecordViewSet, basename="record")
router.register("users", UserViewSet, basename="user")

urlpatterns = [
    path("auth/token/", LoginView.as_view(), name="token-obtain"),
    path("auth/token/refresh/", RefreshView.as_view(), name="token-refresh"),
    path("auth/token/revoke/", LogoutView.as_view(), name="token-revoke"),
    path("me/", MeView.as_view(), name="me"),
    path("dashboard/", ConsolidatedDashboardView.as_view(), name="dashboard"),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("", include(router.urls)),
]
