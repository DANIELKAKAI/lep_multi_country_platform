from __future__ import annotations

from collections import Counter

from django.utils import timezone

from countries.models import Country

from . import cache
from .providers import FederatedStatsProvider, LocalStatsProvider


def collect_stats(countries: list[Country]) -> list[dict]:
    countries = list(countries)

    def compute():
        local = [c for c in countries if not c.is_federated]
        federated = [c for c in countries if c.is_federated]
        stats = LocalStatsProvider().stats_for(local) + FederatedStatsProvider().stats_for(federated)
        return sorted((s.to_dict() for s in stats), key=lambda s: s["name"])

    return cache.get_or_compute([c.pk for c in countries], compute)


def consolidated_dashboard(countries) -> dict:
    per_country = collect_stats(countries)
    available = [c for c in per_country if c["available"]]
    by_status: Counter = Counter()
    for c in available:
        by_status.update(c["by_status"])

    return {
        "generated_at": timezone.now().isoformat(),
        "partial": len(available) != len(per_country),
        "totals": {
            "countries": len(per_country),
            "countries_available": len(available),
            "total_beneficiaries": sum(c["total_beneficiaries"] for c in available),
            "active_beneficiaries": sum(c["active_beneficiaries"] for c in available),
            "registrations_last_30_days": sum(c["registrations_last_30_days"] for c in available),
            "by_status": dict(sorted(by_status.items())),
        },
        "countries": per_country,
    }


def country_dashboard(country: Country) -> dict:
    stats = collect_stats([country])[0]
    return {"generated_at": timezone.now().isoformat(), **stats}
