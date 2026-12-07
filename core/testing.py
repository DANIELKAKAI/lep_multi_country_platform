"""Small test-data builders shared by every app's tests (no external deps)."""
import datetime
import itertools

from accounts.models import Role, User
from countries.models import Country, CountryConfiguration, District, Program

_seq = itertools.count(1)
PASSWORD = "Str0ng-test-pass!"


def make_country(code="WES", name=None, *, workflow="standard", custom_fields=None, **kwargs):
    country = Country.objects.create(code=code, name=name or f"Country {code}", **kwargs)
    CountryConfiguration.objects.create(
        country=country, workflow_key=workflow, custom_fields=custom_fields or []
    )
    District.objects.create(country=country, code="D1", name=f"{code} District 1")
    Program.objects.create(country=country, code="P1", name=f"{code} Program 1")
    return country


def make_user(role=Role.COUNTRY_OFFICER, country=None, username=None, **kwargs):
    return User.objects.create_user(
        username=username or f"user{next(_seq)}",
        password=PASSWORD,
        role=role,
        country=country,
        **kwargs,
    )


def make_record(country, reference=None, status="registered", **kwargs):
    from records.models import OperationalRecord

    defaults = {
        "district": country.districts.first(),
        "program": country.programs.first(),
        "registration_date": datetime.date.today() - datetime.timedelta(days=3),
        "status": status,
    }
    defaults.update(kwargs)
    return OperationalRecord.objects.create(
        country=country, beneficiary_reference=reference or f"{country.code}-{next(_seq):05d}", **defaults
    )


class TenantFixtureMixin:
    """Three countries, one user per role, and a few records in each country.

    Use with ``rest_framework.test.APITestCase``.
    """

    @classmethod
    def setUpTestData(cls):
        cls.wes = make_country("WES", "Westeros")
        cls.ess = make_country(
            "ESS", "Essos", workflow="household_verification",
            custom_fields=[{"key": "household_size", "type": "integer", "min": 1, "max": 30}],
        )
        cls.ult = make_country("ULT", "Ulthos", workflow="direct_enrolment")

        cls.lep_admin = make_user(Role.LEP_ADMIN, None, username="lep_admin")
        cls.wes_admin = make_user(Role.COUNTRY_ADMIN, cls.wes, username="wes_admin")
        cls.wes_officer = make_user(Role.COUNTRY_OFFICER, cls.wes, username="wes_officer")
        cls.ess_officer = make_user(Role.COUNTRY_OFFICER, cls.ess, username="ess_officer")
        cls.ult_admin = make_user(Role.COUNTRY_ADMIN, cls.ult, username="ult_admin")
        cls.unassigned = make_user("", None, username="unassigned")

        cls.wes_records = [make_record(cls.wes) for _ in range(3)]
        cls.ess_records = [make_record(cls.ess) for _ in range(2)]
        cls.ult_records = [make_record(cls.ult, status="enrolled")]

    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()  # throttle counters must not leak between tests

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client
