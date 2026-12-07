"""Tenant model.

A ``Country`` is the tenant boundary. Every piece of operational data hangs
off a country (directly or via a country-owned parent) and every query for
operational data is filtered by the caller's country scope - see
``countries.scoping``.
"""
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from core.models import TimeStampedModel
from records.workflows import validate_workflow_key

from .customization import validate_field_definitions

code_validator = RegexValidator(r"^[A-Z]{3}$", "Use a 3-letter upper-case code, e.g. WES.")
ref_code_validator = RegexValidator(r"^[A-Z0-9_-]{1,20}$", "Use upper-case letters, digits, '-' or '_'.")


class CountryQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Country(TimeStampedModel):
    class DeploymentMode(models.TextChoices):
        SHARED = "shared", "Shared - data hosted on the central platform"
        FEDERATED = "federated", "Federated - country runs its own node"

    code = models.CharField(max_length=3, unique=True, validators=[code_validator])
    name = models.CharField(max_length=100, unique=True)
    timezone = models.CharField(max_length=64, default="UTC")
    currency = models.CharField(max_length=3, default="USD")
    is_active = models.BooleanField(default=True)

    # --- deployment / data residency -------------------------------------
    deployment_mode = models.CharField(
        max_length=16, choices=DeploymentMode.choices, default=DeploymentMode.SHARED
    )
    data_region = models.CharField(
        max_length=64, blank=True, help_text="Where this country's data must reside, e.g. 'eu-west-1'."
    )
    api_base_url = models.URLField(
        blank=True, help_text="Federated only: base URL of the country node, e.g. https://essos.lep.org"
    )
    api_credential_ref = models.CharField(
        max_length=100,
        blank=True,
        help_text="Federated only: NAME of the env var / secret holding the service token. "
        "The secret itself is never stored in the database.",
    )

    objects = CountryQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "countries"
        constraints = [
            models.CheckConstraint(
                name="country_federated_requires_api",
                condition=Q(deployment_mode="shared")
                | (Q(deployment_mode="federated") & ~Q(api_base_url="") & ~Q(api_credential_ref="")),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"

    @property
    def is_federated(self) -> bool:
        return self.deployment_mode == self.DeploymentMode.FEDERATED

    def get_config(self) -> "CountryConfiguration":
        """Return the configuration, falling back to unsaved defaults."""
        try:
            return self.config
        except CountryConfiguration.DoesNotExist:
            return CountryConfiguration(country=self)


class CountryConfiguration(TimeStampedModel):
    """Per-country customisation, kept as data rather than code branches."""

    country = models.OneToOneField(Country, on_delete=models.CASCADE, related_name="config")
    workflow_key = models.CharField(
        max_length=50, default="standard", validators=[validate_workflow_key],
        help_text="Which registered workflow (records/workflows.py) this country uses.",
    )
    beneficiary_reference_pattern = models.CharField(
        max_length=200,
        default=r"^[A-Z0-9-]{4,32}$",
        help_text="Regex every beneficiary reference must match in this country.",
    )
    require_district = models.BooleanField(default=True)
    max_backdate_days = models.PositiveIntegerField(
        default=365, help_text="How far in the past a registration date may be."
    )
    custom_fields = models.JSONField(
        default=list, blank=True, validators=[validate_field_definitions],
        help_text="Extra record fields captured in this country. See countries/customization.py.",
    )
    feature_flags = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "country configuration"

    def __str__(self) -> str:
        return f"Configuration for {self.country.name}"

    def clean(self):
        import re

        try:
            re.compile(self.beneficiary_reference_pattern)
        except re.error as exc:
            raise ValidationError({"beneficiary_reference_pattern": f"Invalid regex: {exc}"}) from None
        if not isinstance(self.feature_flags, dict):
            raise ValidationError({"feature_flags": "Must be an object of flag -> value."})


class CountryOwnedModel(TimeStampedModel):
    """Reference data that belongs to exactly one country."""

    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="%(class)ss")
    code = models.CharField(max_length=20, validators=[ref_code_validator])
    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["country__name", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.country.code})"


class District(CountryOwnedModel):
    class Meta(CountryOwnedModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["country", "code"], name="district_unique_code_per_country"),
            models.UniqueConstraint(fields=["country", "name"], name="district_unique_name_per_country"),
        ]


class Program(CountryOwnedModel):
    class Meta(CountryOwnedModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["country", "code"], name="program_unique_code_per_country"),
        ]
