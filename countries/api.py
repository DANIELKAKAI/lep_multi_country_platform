from django_filters import rest_framework as filters
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.throttling import ThrottleBeforePermissionsMixin
from analytics.services import country_dashboard
from core.tenancy import TenantScopedViewSetMixin
from records.workflows import get_workflow

from .models import Country, District, Program


class ReferenceItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    code = serializers.CharField()
    name = serializers.CharField()


class CountrySerializer(serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ["id", "code", "name", "timezone", "currency", "is_active", "deployment_mode", "data_region"]


class CountryDetailSerializer(CountrySerializer):
    """Adds everything a client needs to render this country's record form."""

    configuration = serializers.SerializerMethodField()
    districts = serializers.SerializerMethodField()
    programs = serializers.SerializerMethodField()

    class Meta(CountrySerializer.Meta):
        fields = CountrySerializer.Meta.fields + ["configuration", "districts", "programs"]

    def get_configuration(self, country) -> dict:
        config = country.get_config()
        workflow = get_workflow(config.workflow_key)
        return {
            "workflow": {
                "key": workflow.key,
                "label": workflow.label,
                "initial_status": workflow.initial_status,
                "statuses": workflow.statuses(),
                "transitions": {k: sorted(v) for k, v in workflow.transitions.items()},
            },
            "beneficiary_reference_pattern": config.beneficiary_reference_pattern,
            "require_district": config.require_district,
            "max_backdate_days": config.max_backdate_days,
            "custom_fields": config.custom_fields,
            "feature_flags": config.feature_flags,
        }

    def _active(self, qs):
        return ReferenceItemSerializer(qs.filter(is_active=True).order_by("name"), many=True).data

    def get_districts(self, country) -> list[dict]:
        return self._active(District.objects.filter(country=country))

    def get_programs(self, country) -> list[dict]:
        return self._active(Program.objects.filter(country=country))


class CountryFilter(filters.FilterSet):
    class Meta:
        model = Country
        fields = ["is_active", "deployment_mode"]


@extend_schema(tags=["Countries"])
class CountryViewSet(ThrottleBeforePermissionsMixin, TenantScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    """Countries visible to the caller (all for LEP admins, own country otherwise)."""

    tenant_field = "pk"
    filterset_class = CountryFilter
    search_fields = ["name", "code"]
    ordering_fields = ["name", "code"]
    ordering = ["name"]

    def base_queryset(self):
        return Country.objects.select_related("config")

    def get_serializer_class(self):
        return CountryDetailSerializer if self.action == "retrieve" else CountrySerializer

    @extend_schema(responses=inline_serializer("CountryDashboard", {"total_beneficiaries": serializers.IntegerField(),
                                                                     "by_status": serializers.DictField()}))
    @action(detail=True, methods=["get"])
    def dashboard(self, request, pk=None):
        """Operational statistics for one country (subject to country scope)."""
        return Response(country_dashboard(self.get_object()))
