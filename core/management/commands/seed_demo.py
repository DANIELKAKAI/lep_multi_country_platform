"""Seed demo countries, users and records.

Idempotent: safe to re-run; it tops up to the target counts.
Refuses to run with DEBUG off unless --force (never ship demo passwords).
"""
import datetime
import random

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Role, User
from countries.models import Country, CountryConfiguration, District, Program
from records.models import OperationalRecord
from records.workflows import get_workflow

COUNTRIES = [
    {
        "code": "WES", "name": "Westeros", "timezone": "Europe/London", "currency": "GBP",
        "data_region": "eu-west", "target": 120,
        "config": {"workflow_key": "standard", "beneficiary_reference_pattern": r"^WES-\d{5}$"},
        "districts": [("KL", "King's Landing"), ("WF", "Winterfell"), ("RR", "Riverrun")],
        "programs": [("CT", "Cash Transfers"), ("LH", "Livelihoods")],
    },
    {
        "code": "ESS", "name": "Essos", "timezone": "Asia/Dubai", "currency": "AED",
        "data_region": "me-central", "target": 85,
        "config": {
            "workflow_key": "household_verification",
            "beneficiary_reference_pattern": r"^ESS-\d{5}$",
            "custom_fields": [
                {"key": "household_size", "type": "integer", "min": 1, "max": 30, "label": "Household size"},
                {"key": "livelihood", "type": "choice", "options": ["farming", "fishing", "trading", "other"]},
            ],
        },
        "districts": [("MR", "Meereen"), ("PE", "Pentos"), ("BR", "Braavos")],
        "programs": [("FS", "Food Security"), ("ED", "Education Grants"), ("HC", "Health Cover")],
    },
    {
        "code": "ULT", "name": "Ulthos", "timezone": "Pacific/Auckland", "currency": "NZD",
        "data_region": "ap-southeast", "target": 95,
        "config": {
            "workflow_key": "direct_enrolment",
            "beneficiary_reference_pattern": r"^ULT-\d{5}$",
            "require_district": False,
            "feature_flags": {"offline_capture": True},
        },
        "districts": [("NF", "Northern Forest"), ("CS", "Coast")],
        "programs": [("ER", "Emergency Response")],
    },
]


class Command(BaseCommand):
    help = "Create demo countries, users (one per role) and operational records."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="Demo-pass-2026!", help="Password for all demo users.")
        parser.add_argument("--force", action="store_true", help="Allow running with DEBUG=False.")
        parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducible data.")

    @transaction.atomic
    def handle(self, *args, password, force, seed, **options):
        if not settings.DEBUG and not force:
            raise CommandError("Refusing to seed demo users with DEBUG=False. Use --force if you really mean it.")
        rng = random.Random(seed)

        self._user("lep_admin", password, Role.LEP_ADMIN, None, is_staff=True, is_superuser=True)
        for spec in COUNTRIES:
            country = self._country(spec)
            self._user(f"{spec['code'].lower()}_admin", password, Role.COUNTRY_ADMIN, country)
            officer = self._user(f"{spec['code'].lower()}_officer", password, Role.COUNTRY_OFFICER, country)
            created = self._records(country, spec, officer, rng)
            self.stdout.write(f"  {country.name}: {country.records.count()} records ({created} new)")

        self.stdout.write(self.style.SUCCESS(
            f"Demo data ready. Users: lep_admin, <wes|ess|ult>_admin, <wes|ess|ult>_officer / password: {password}"
        ))

    def _country(self, spec):
        country, _ = Country.objects.update_or_create(
            code=spec["code"],
            defaults={k: spec[k] for k in ("name", "timezone", "currency", "data_region")},
        )
        CountryConfiguration.objects.update_or_create(country=country, defaults=spec["config"])
        for code, name in spec["districts"]:
            District.objects.get_or_create(country=country, code=code, defaults={"name": name})
        for code, name in spec["programs"]:
            Program.objects.get_or_create(country=country, code=code, defaults={"name": name})
        return country

    def _user(self, username, password, role, country, **extra):
        user, created = User.objects.get_or_create(
            username=username, defaults={"role": role, "country": country, "email": f"{username}@lep.example", **extra}
        )
        if created:
            user.set_password(password)
            user.save()
        return user

    def _records(self, country, spec, officer, rng):
        existing = country.records.count()
        missing = spec["target"] - existing
        if missing <= 0:
            return 0
        workflow = get_workflow(country.config.workflow_key)
        statuses = workflow.statuses()
        weights = [6 if s == workflow.initial_status else 2 for s in statuses]
        districts = list(country.districts.all())
        programs = list(country.programs.all())
        today = datetime.date.today()
        fields = country.config.custom_fields
        records = []
        for n in range(existing + 1, spec["target"] + 1):
            extra = {}
            if any(f["key"] == "household_size" for f in fields):
                extra = {"household_size": rng.randint(1, 9), "livelihood": rng.choice(["farming", "fishing", "trading"])}
            records.append(OperationalRecord(
                country=country,
                beneficiary_reference=f"{country.code}-{n:05d}",
                district=rng.choice(districts),
                program=rng.choice(programs),
                status=rng.choices(statuses, weights)[0],
                registration_date=today - datetime.timedelta(days=rng.randint(0, 300)),
                extra_data=extra,
                created_by=officer,
                updated_by=officer,
            ))
        # bulk_create skips save(); data above is consistent by construction.
        OperationalRecord.objects.bulk_create(records)
        return len(records)
