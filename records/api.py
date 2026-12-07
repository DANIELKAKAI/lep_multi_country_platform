from django_filters import rest_framework as filters
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.exceptions import Conflict
from core.api.permissions import HasPlatformRole, RecordAccess
from core.api.throttling import RecordWriteThrottle, ThrottleBeforePermissionsMixin
from core.tenancy import TenantScopedViewSetMixin

from . import services
from .models import OperationalRecord
from .serializers import OperationalRecordCreateSerializer, OperationalRecordSerializer, TransitionSerializer
from .workflows import RecordStatus


class RecordFilter(filters.FilterSet):
    country = filters.NumberFilter(field_name="country_id")
    country_code = filters.CharFilter(field_name="country__code", lookup_expr="iexact")
    district = filters.NumberFilter(field_name="district_id")
    program = filters.NumberFilter(field_name="program_id")
    status = filters.MultipleChoiceFilter(choices=RecordStatus.choices)
    registered_from = filters.DateFilter(field_name="registration_date", lookup_expr="gte")
    registered_to = filters.DateFilter(field_name="registration_date", lookup_expr="lte")

    class Meta:
        model = OperationalRecord
        fields = ["country", "country_code", "district", "program", "status", "registered_from", "registered_to"]


@extend_schema(tags=["Records"])
class OperationalRecordViewSet(
    ThrottleBeforePermissionsMixin,
    TenantScopedViewSetMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """Country-scoped operational records.

    Records are not editable or deletable through the API: status changes go
    through the workflow-validated ``transition`` action and every change is
    audited. Corrections are an admin operation (see API.md).
    """

    permission_classes = [HasPlatformRole, RecordAccess]
    throttle_scope = "record_write"
    filterset_class = RecordFilter
    search_fields = ["^beneficiary_reference"]  # prefix match, case-insensitive
    ordering_fields = ["registration_date", "created_at", "beneficiary_reference", "status"]
    ordering = ["-registration_date", "-created_at"]

    def get_throttles(self):
        return [*super().get_throttles(), RecordWriteThrottle()]

    def base_queryset(self):
        return OperationalRecord.objects.select_related("country", "district", "program", "created_by")

    def get_serializer_class(self):
        if self.action == "create":
            return OperationalRecordCreateSerializer
        if self.action == "transition":
            return TransitionSerializer
        return OperationalRecordSerializer

    @extend_schema(
        request=OperationalRecordCreateSerializer,
        responses={201: OperationalRecordSerializer, 400: OpenApiResponse(description="Validation error"),
                   403: OpenApiResponse(description="Not allowed for this role/country"),
                   409: OpenApiResponse(description="Duplicate beneficiary reference")},
    )
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            record = services.create_record(
                actor=request.user, country=request.user.country, data=serializer.validated_data, request=request
            )
        except services.DuplicateRecord:
            raise Conflict("A record with this beneficiary reference already exists in this country.") from None
        body = OperationalRecordSerializer(record, context=self.get_serializer_context()).data
        location = request.build_absolute_uri(f"{record.pk}/")
        return Response(body, status=status.HTTP_201_CREATED, headers={"Location": location})

    @extend_schema(request=TransitionSerializer, responses={200: OperationalRecordSerializer})
    @action(detail=True, methods=["post"])
    def transition(self, request, pk=None):
        """Move a record to a new status according to its country's workflow."""
        self.get_object()  # 404 if outside caller's scope
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = services.transition_record(
            actor=request.user,
            record_id=pk,
            queryset=self.get_queryset(),
            target=serializer.validated_data["status"],
            note=serializer.validated_data["note"],
            extra_data=serializer.validated_data["extra_data"],
            request=request,
        )
        return Response(OperationalRecordSerializer(record, context=self.get_serializer_context()).data)
