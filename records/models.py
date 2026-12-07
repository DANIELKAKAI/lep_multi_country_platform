import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from core.models import TimeStampedModel
from countries.models import Country, District, Program

from .workflows import RecordStatus


class OperationalRecord(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name="records")
    beneficiary_reference = models.CharField(max_length=64)
    district = models.ForeignKey(District, on_delete=models.PROTECT, null=True, blank=True, related_name="records")
    program = models.ForeignKey(Program, on_delete=models.PROTECT, related_name="records")
    status = models.CharField(max_length=16, choices=RecordStatus.choices, default=RecordStatus.REGISTERED)
    registration_date = models.DateField()
    extra_data = models.JSONField(default=dict, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="records_created"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="records_updated"
    )

    class Meta:
        ordering = ["-registration_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["country", "beneficiary_reference"], name="record_unique_reference_per_country"
            ),
        ]
        indexes = [
            models.Index(fields=["country", "status"], name="record_country_status_idx"),
            models.Index(fields=["country", "-registration_date"], name="record_country_regdate_idx"),
            models.Index(fields=["country", "program"], name="record_country_program_idx"),
            models.Index(fields=["country", "district"], name="record_country_district_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.beneficiary_reference} ({self.country_id})"

    def clean(self):
        errors = {}
        if self.district_id and self.country_id and self.district.country_id != self.country_id:
            errors["district"] = "District does not belong to this record's country."
        if self.program_id and self.country_id and self.program.country_id != self.country_id:
            errors["program"] = "Program does not belong to this record's country."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


class AuditEvent(models.Model):

    class Action(models.TextChoices):
        RECORD_CREATED = "record.created"
        RECORD_STATUS_CHANGED = "record.status_changed"

    id = models.BigAutoField(primary_key=True)
    occurred_at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    country = models.ForeignKey(Country, on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=50, choices=Action.choices)
    target_type = models.CharField(max_length=50)
    target_id = models.CharField(max_length=64)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["country", "-occurred_at"], name="audit_country_time_idx"),
            models.Index(fields=["target_type", "target_id"], name="audit_target_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.occurred_at:%Y-%m-%d %H:%M} {self.action} {self.target_type}:{self.target_id}"
