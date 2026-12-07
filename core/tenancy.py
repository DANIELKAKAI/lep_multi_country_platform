from __future__ import annotations

from django.db.models import QuerySet


def scope_to_user(queryset: QuerySet, user, *, country_field: str = "country") -> QuerySet:
    if user is None or not user.is_authenticated or not user.is_active:
        return queryset.none()
    if user.is_lep_admin:
        return queryset
    if user.is_country_scoped:
        return queryset.filter(**{f"{country_field}_id" if country_field != "pk" else "pk": user.country_id})
    return queryset.none()


class TenantScopedViewSetMixin:
    """DRF mixin: subclasses define ``base_queryset()`` and ``tenant_field``."""

    tenant_field = "country"

    def base_queryset(self) -> QuerySet:  # pragma: no cover - abstract
        raise NotImplementedError

    def get_queryset(self):
        return scope_to_user(self.base_queryset(), self.request.user, country_field=self.tenant_field)
