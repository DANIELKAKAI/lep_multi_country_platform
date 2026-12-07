"""Country workflows as pluggable strategies.

A *workflow* decides which status transitions a record may go through, who
may perform them, and any extra business rules a country needs. Countries
select a workflow by key on ``CountryConfiguration.workflow_key``, so:

* most variation is data (pick a workflow, declare custom fields), and
* a substantially different process is one new subclass registered here -
  no ``if country == "essos"`` branches anywhere else in the codebase.

This module deliberately imports no models so it can be used from model
validation, serializers and admin without import cycles.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import models

if TYPE_CHECKING:  # pragma: no cover
    from accounts.models import User


class RecordStatus(models.TextChoices):
    """Global superset of statuses. Each workflow uses a subset."""

    REGISTERED = "registered", "Registered"
    VERIFIED = "verified", "Verified"
    ENROLLED = "enrolled", "Enrolled"
    SUSPENDED = "suspended", "Suspended"
    GRADUATED = "graduated", "Graduated"
    EXITED = "exited", "Exited"


S = RecordStatus


class BaseWorkflow:
    key: str = ""
    label: str = ""
    initial_status: str = S.REGISTERED
    transitions: dict[str, set[str]] = {}
    # Target statuses only a Country Administrator may set (e.g. exits).
    admin_only_targets: set[str] = {S.EXITED}

    # ---- queries ---------------------------------------------------------
    def statuses(self) -> list[str]:
        found = {self.initial_status, *self.transitions}
        for targets in self.transitions.values():
            found |= targets
        return [s for s in S.values if s in found]

    def allowed_targets(self, current: str) -> set[str]:
        return set(self.transitions.get(current, set()))

    # ---- hooks -----------------------------------------------------------
    def validate_new_record(self, *, extra_data: dict) -> None:
        """Extra create-time rules beyond field validation. Override as needed."""

    def validate_transition(self, *, current: str, target: str, user: "User", extra_data: dict) -> None:
        if target not in self.allowed_targets(current):
            allowed = sorted(self.allowed_targets(current)) or ["(none - terminal status)"]
            raise ValidationError(
                {"status": f"Cannot move from '{current}' to '{target}'. Allowed: {', '.join(allowed)}."}
            )
        if target in self.admin_only_targets and not user.is_country_admin:
            raise ValidationError({"status": f"Only a Country Administrator may set status '{target}'."})


_REGISTRY: dict[str, BaseWorkflow] = {}


def register(cls: type[BaseWorkflow]) -> type[BaseWorkflow]:
    if not cls.key or cls.key in _REGISTRY:
        raise RuntimeError(f"Workflow key '{cls.key}' is empty or already registered.")
    _REGISTRY[cls.key] = cls()
    return cls


def get_workflow(key: str) -> BaseWorkflow:
    try:
        return _REGISTRY[key]
    except KeyError:
        raise ValidationError(f"Unknown workflow '{key}'.") from None


def workflow_choices() -> list[tuple[str, str]]:
    return [(key, wf.label) for key, wf in sorted(_REGISTRY.items())]


def validate_workflow_key(value: str) -> None:
    if value not in _REGISTRY:
        raise ValidationError(f"Unknown workflow '{value}'. Available: {', '.join(sorted(_REGISTRY))}.")


# ---------------------------------------------------------------------------
# Concrete workflows
# ---------------------------------------------------------------------------
@register
class StandardWorkflow(BaseWorkflow):
    """Default LEP process: register -> verify -> enrol -> graduate."""

    key = "standard"
    label = "Standard (register, verify, enrol, graduate)"
    transitions = {
        S.REGISTERED: {S.VERIFIED, S.EXITED},
        S.VERIFIED: {S.ENROLLED, S.EXITED},
        S.ENROLLED: {S.GRADUATED, S.EXITED},
        S.GRADUATED: set(),
        S.EXITED: set(),
    }


@register
class HouseholdVerificationWorkflow(StandardWorkflow):
    """Adds suspension and requires a verified household size before enrolment."""

    key = "household_verification"
    label = "Household verification (adds suspension, household checks)"
    transitions = {
        S.REGISTERED: {S.VERIFIED, S.EXITED},
        S.VERIFIED: {S.ENROLLED, S.EXITED},
        S.ENROLLED: {S.SUSPENDED, S.GRADUATED, S.EXITED},
        S.SUSPENDED: {S.ENROLLED, S.EXITED},
        S.GRADUATED: set(),
        S.EXITED: set(),
    }
    admin_only_targets = {S.EXITED, S.SUSPENDED}

    def validate_transition(self, *, current, target, user, extra_data):
        super().validate_transition(current=current, target=target, user=user, extra_data=extra_data)
        if target == S.ENROLLED and not extra_data.get("household_size"):
            raise ValidationError({"extra_data": "household_size must be recorded before enrolment."})


@register
class DirectEnrolmentWorkflow(BaseWorkflow):
    """Emergency-response style: beneficiaries are enrolled on registration."""

    key = "direct_enrolment"
    label = "Direct enrolment (no verification step)"
    initial_status = S.ENROLLED
    transitions = {
        S.ENROLLED: {S.GRADUATED, S.EXITED},
        S.GRADUATED: set(),
        S.EXITED: set(),
    }
