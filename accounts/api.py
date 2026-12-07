from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django_filters import rest_framework as filters
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import IsAuthenticated

from core.api.permissions import HasPlatformRole, IsLEPOrCountryAdmin
from core.api.throttling import ThrottleBeforePermissionsMixin
from core.tenancy import TenantScopedViewSetMixin
from countries.models import Country

from .models import COUNTRY_ROLES, Role, User


class UserSerializer(serializers.ModelSerializer):
    country = serializers.PrimaryKeyRelatedField(queryset=Country.objects.all(), allow_null=True, required=False)
    country_code = serializers.CharField(source="country.code", read_only=True, default=None)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name", "role", "country", "country_code",
            "is_active", "last_login", "date_joined", "password",
        ]
        read_only_fields = ["id", "is_active", "last_login", "date_joined"]

    def validate(self, attrs):
        actor = self.context["request"].user
        role, country = attrs.get("role", ""), attrs.get("country")

        if actor.is_country_admin:
            # Country admins can only create staff inside their own country.
            if role not in COUNTRY_ROLES:
                raise PermissionDenied("Country Administrators can only create country staff.")
            if country is None:
                attrs["country"] = country = actor.country
            if country.pk != actor.country_id:
                raise PermissionDenied("You can only create users in your assigned country.")

        if role in COUNTRY_ROLES and country is None:
            raise serializers.ValidationError({"country": "Country roles must be assigned to a country."})
        if role in ("", Role.LEP_ADMIN) and country is not None:
            raise serializers.ValidationError({"country": "LEP Administrators are not assigned to a country."})

        candidate = User(**{k: v for k, v in attrs.items() if k != "password"})
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from None
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class UserFilter(filters.FilterSet):
    class Meta:
        model = User
        fields = ["role", "country", "is_active"]


@extend_schema(tags=["Users"])
class UserViewSet(
    ThrottleBeforePermissionsMixin,
    TenantScopedViewSetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """List / create users. LEP admins: everyone. Country admins: own country. Officers: denied."""

    serializer_class = UserSerializer
    permission_classes = [HasPlatformRole, IsLEPOrCountryAdmin]
    filterset_class = UserFilter
    search_fields = ["username", "email", "first_name", "last_name"]
    ordering_fields = ["username", "date_joined", "last_login"]
    ordering = ["username"]

    def base_queryset(self):
        return User.objects.select_related("country")

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):  # OpenAPI schema generation
            return qs
        if not self.request.user.is_lep_admin:
            # Country admins never see platform-level accounts even if a
            # future data bug gave one a country.
            qs = qs.filter(role__in=COUNTRY_ROLES)
        return qs


@extend_schema(tags=["Users"])
class MeView(ThrottleBeforePermissionsMixin, RetrieveAPIView):
    """The authenticated user's own profile and effective scope."""

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user
