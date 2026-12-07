import datetime
import re
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from core.api.exceptions import Conflict
from countries.customization import clean_extra_data
from countries.models import Country, District, Program

from .models import OperationalRecord
from .workflows import RecordStatus


class _Ref(serializers.Serializer):
    id = serializers.IntegerField()
    code = serializers.CharField()
    name = serializers.CharField()


class OperationalRecordSerializer(serializers.ModelSerializer):
    """Read representation."""

    country = serializers.SerializerMethodField()
    district = _Ref(read_only=True)
    program = _Ref(read_only=True)
    created_by = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = OperationalRecord
        fields = [
            "id", "beneficiary_reference", "country", "district", "program", "status",
            "registration_date", "extra_data", "created_by", "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_country(self, record) -> dict:
        return {"id": record.country_id, "code": record.country.code, "name": record.country.name}


class OperationalRecordCreateSerializer(serializers.Serializer):
    """Write representation. Country comes from the caller's assignment.

    District/program ids are resolved *within the caller's country only*, so
    an id from another country is indistinguishable from a non-existent id
    (no cross-tenant probing).
    """

    country = serializers.PrimaryKeyRelatedField(
        queryset=Country.objects.all(), required=False,
        help_text="Optional. Must equal your assigned country if supplied.",
    )
    beneficiary_reference = serializers.CharField(max_length=64, trim_whitespace=True)
    district = serializers.PrimaryKeyRelatedField(queryset=District.objects.none(), required=False, allow_null=True)
    program = serializers.PrimaryKeyRelatedField(queryset=Program.objects.none())
    registration_date = serializers.DateField()
    extra_data = serializers.JSONField(required=False, default=dict)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")  # absent during OpenAPI schema generation
        country_id = getattr(getattr(request, "user", None), "country_id", None)
        self.fields["district"].queryset = District.objects.filter(country_id=country_id, is_active=True)
        self.fields["program"].queryset = Program.objects.filter(country_id=country_id, is_active=True)

    @property
    def target_country(self) -> Country:
        return self.context["request"].user.country

    def validate_country(self, country):
        if country.pk != self.context["request"].user.country_id:
            raise PermissionDenied("You can only create records in your assigned country.")
        return country

    def validate_beneficiary_reference(self, value):
        value = value.upper()
        pattern = self.target_country.get_config().beneficiary_reference_pattern
        if not re.fullmatch(pattern, value):
            raise serializers.ValidationError(
                f"Does not match this country's reference format ({pattern})."
            )
        return value

    def validate_registration_date(self, value: datetime.date):
        country = self.target_country
        today = timezone.now().astimezone(ZoneInfo(country.timezone)).date()
        if value > today:
            raise serializers.ValidationError("Registration date cannot be in the future.")
        limit = country.get_config().max_backdate_days
        if value < today - datetime.timedelta(days=limit):
            raise serializers.ValidationError(f"Registration date cannot be more than {limit} days ago.")
        return value

    def validate_extra_data(self, value):
        try:
            return clean_extra_data(self.target_country.get_config().custom_fields, value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict["extra_data"]) from None

    def validate(self, attrs):
        attrs.pop("country", None)
        if self.target_country.get_config().require_district and not attrs.get("district"):
            raise serializers.ValidationError({"district": "A district is required in this country."})
        if OperationalRecord.objects.filter(
            country=self.target_country, beneficiary_reference=attrs["beneficiary_reference"]
        ).exists():
            raise Conflict("A record with this beneficiary reference already exists in this country.")
        return attrs


class TransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=RecordStatus.choices)
    note = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")
    extra_data = serializers.JSONField(required=False, default=dict)
