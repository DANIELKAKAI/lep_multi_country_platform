from __future__ import annotations

import datetime
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

import requests
from django.conf import settings
from django.db.models import Count, Max
from django.utils import timezone

from countries.models import Country
from records.models import OperationalRecord
from records.workflows import RecordStatus

logger = logging.getLogger("lep.analytics")

INACTIVE_STATUSES = {RecordStatus.GRADUATED, RecordStatus.EXITED}


@dataclass
class CountryStats:
    country_id: int
    code: str
    name: str
    deployment_mode: str
    source: str
    available: bool = True
    error: str | None = None
    total_beneficiaries: int = 0
    active_beneficiaries: int = 0
    registrations_last_30_days: int = 0
    last_registration_date: str | None = None
    by_status: dict[str, int] = field(default_factory=dict)
    by_program: list[dict] = field(default_factory=list)
    by_district: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _base(country: Country, source: str) -> CountryStats:
    return CountryStats(
        country_id=country.pk, code=country.code, name=country.name,
        deployment_mode=country.deployment_mode, source=source,
    )


class LocalStatsProvider:
    source = "local"

    def stats_for(self, countries: list[Country]) -> list[CountryStats]:
        if not countries:
            return []
        stats = {c.pk: _base(c, self.source) for c in countries}
        records = OperationalRecord.objects.filter(country_id__in=stats.keys())
        since = timezone.now().date() - datetime.timedelta(days=30)

        # Each query is a single GROUP BY served by a (country, ...) index.
        for row in records.values("country_id", "status").annotate(n=Count("pk")).order_by():
            s = stats[row["country_id"]]
            s.by_status[row["status"]] = row["n"]
            s.total_beneficiaries += row["n"]
            if row["status"] not in INACTIVE_STATUSES:
                s.active_beneficiaries += row["n"]

        recent = (
            records.filter(registration_date__gte=since)
            .values("country_id").annotate(n=Count("pk")).order_by()
        )
        for row in recent:
            stats[row["country_id"]].registrations_last_30_days = row["n"]

        for row in records.values("country_id").annotate(last=Max("registration_date")).order_by():
            stats[row["country_id"]].last_registration_date = row["last"].isoformat() if row["last"] else None

        for dimension, target in (("program", "by_program"), ("district", "by_district")):
            rows = (
                records.values("country_id", f"{dimension}__code", f"{dimension}__name")
                .annotate(n=Count("pk")).order_by("country_id", f"{dimension}__name")
            )
            for row in rows:
                getattr(stats[row["country_id"]], target).append(
                    {"code": row[f"{dimension}__code"], "name": row[f"{dimension}__name"], "count": row["n"]}
                )
        for s in stats.values():
            s.by_status = dict(sorted(s.by_status.items()))
        return list(stats.values())


class FederatedStatsProvider:
    source = "federated"
    REQUIRED_KEYS = {"total_beneficiaries", "active_beneficiaries", "by_status"}

    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def stats_for(self, countries: list[Country]) -> list[CountryStats]:
        if not countries:
            return []
        with ThreadPoolExecutor(max_workers=min(8, len(countries))) as pool:
            return list(pool.map(self._fetch_one, countries))

    def _fetch_one(self, country: Country) -> CountryStats:
        stats = _base(country, self.source)
        token = os.environ.get(country.api_credential_ref or "", "")
        if not token:
            return self._unavailable(stats, "Federation credential is not configured.")
        url = f"{country.api_base_url.rstrip('/')}/api/v1/dashboard/"
        try:
            response = self.session.get(
                url,
                params={"country_code": country.code},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=settings.FEDERATION_HTTP_TIMEOUT,
            )
            response.raise_for_status()
            remote = next(c for c in response.json()["countries"] if c["code"] == country.code)
            if not self.REQUIRED_KEYS <= set(remote) or not remote.get("available", True):
                raise ValueError("unexpected or unavailable payload")
        except (requests.RequestException, ValueError, KeyError, StopIteration, TypeError) as exc:
            # Log the detail server-side; expose only a generic reason.
            logger.warning("Federated stats failed country=%s url=%s error=%r", country.code, url, exc)
            return self._unavailable(stats, "Country node unreachable or returned an invalid response.")

        for key in ("total_beneficiaries", "active_beneficiaries", "registrations_last_30_days",
                    "last_registration_date", "by_status", "by_program", "by_district"):
            if key in remote:
                setattr(stats, key, remote[key])
        return stats

    @staticmethod
    def _unavailable(stats: CountryStats, reason: str) -> CountryStats:
        stats.available = False
        stats.error = reason
        return stats
