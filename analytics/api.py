from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api.permissions import HasPlatformRole, IsLEPAdmin
from core.api.throttling import ThrottleBeforePermissionsMixin
from countries.models import Country

from . import services


@extend_schema(
    tags=["Dashboards"],
    parameters=[OpenApiParameter("country_code", str, description="Restrict to one country (e.g. ESS).")],
    responses=inline_serializer("ConsolidatedDashboard", {"totals": serializers.DictField(),
                                                          "countries": serializers.ListField()}),
)
class ConsolidatedDashboardView(ThrottleBeforePermissionsMixin, APIView):
    """Consolidated statistics across all active countries. LEP Administrators only.

    This is also the endpoint a federated country node exposes to the
    central platform (called with a node-local service account).
    """

    permission_classes = [HasPlatformRole, IsLEPAdmin]

    def get(self, request):
        countries = Country.objects.active().select_related("config")
        code = request.query_params.get("country_code")
        if code:
            countries = countries.filter(code__iexact=code)
        return Response(services.consolidated_dashboard(countries))
