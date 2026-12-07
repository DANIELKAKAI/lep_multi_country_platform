"""Users, roles and country assignment.

Design: one role and (for country roles) exactly one country per user,
enforced by a database CHECK constraint so an invalid combination - e.g. a
Country Officer with no country, or an LEP Administrator pinned to one
country - cannot exist no matter which code path writes the row.

See TECHNICAL_DECISIONS.md for why this was chosen over a many-to-many
membership table, and how to migrate to one if multi-country staff appear.
"""
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Role(models.TextChoices):
    LEP_ADMIN = "lep_admin", "LEP Administrator"
    COUNTRY_ADMIN = "country_admin", "Country Administrator"
    COUNTRY_OFFICER = "country_officer", "Country Officer"


COUNTRY_ROLES = (Role.COUNTRY_ADMIN, Role.COUNTRY_OFFICER)


class LEPUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # Platform superusers are HQ staff: give them the global role so the
        # role/country constraint holds and they can see the central dashboard.
        extra_fields.setdefault("role", Role.LEP_ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    role = models.CharField(
        max_length=32,
        choices=Role.choices,
        blank=True,
        default="",
        help_text="Blank = no data access (e.g. a newly invited account awaiting assignment).",
    )
    country = models.ForeignKey(
        "countries.Country",
        on_delete=models.PROTECT,  # never silently orphan or delete staff accounts
        null=True,
        blank=True,
        related_name="users",
    )

    objects = LEPUserManager()

    class Meta:
        ordering = ["username"]
        indexes = [models.Index(fields=["country", "role"], name="user_country_role_idx")]
        constraints = [
            models.CheckConstraint(
                name="user_role_country_consistent",
                condition=(
                    (Q(role__in=["", Role.LEP_ADMIN]) & Q(country__isnull=True))
                    | (Q(role__in=list(COUNTRY_ROLES)) & Q(country__isnull=False))
                ),
            ),
        ]

    # ---- role helpers (used everywhere instead of comparing strings) -------
    @property
    def is_lep_admin(self) -> bool:
        return self.is_active and self.role == Role.LEP_ADMIN

    @property
    def is_country_admin(self) -> bool:
        return self.is_active and self.role == Role.COUNTRY_ADMIN and self.country_id is not None

    @property
    def is_country_officer(self) -> bool:
        return self.is_active and self.role == Role.COUNTRY_OFFICER and self.country_id is not None

    @property
    def is_country_scoped(self) -> bool:
        return self.is_country_admin or self.is_country_officer

    def clean(self):
        super().clean()
        if self.role in COUNTRY_ROLES and not self.country_id:
            raise ValidationError({"country": "Country roles must be assigned to a country."})
        if self.role in ("", Role.LEP_ADMIN) and self.country_id:
            raise ValidationError({"country": "LEP Administrators and unassigned users have no country."})
