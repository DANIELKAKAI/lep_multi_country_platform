from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.testing import make_country, make_user

from .models import Role, User


class RoleCountryConstraintTests(TestCase):
    def setUp(self):
        self.country = make_country("WES")

    def test_country_roles_require_a_country(self):
        for role in (Role.COUNTRY_ADMIN, Role.COUNTRY_OFFICER):
            with self.subTest(role=role), transaction.atomic(), self.assertRaises(IntegrityError):
                make_user(role=role, country=None)

    def test_lep_admin_cannot_be_pinned_to_a_country(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            make_user(role=Role.LEP_ADMIN, country=self.country)

    def test_model_clean_reports_friendly_errors(self):
        user = User(username="x", role=Role.COUNTRY_OFFICER)
        with self.assertRaises(ValidationError):
            user.clean()
        user = User(username="y", role=Role.LEP_ADMIN, country=self.country)
        with self.assertRaises(ValidationError):
            user.clean()

    def test_superuser_defaults_to_lep_admin(self):
        su = User.objects.create_superuser("root", "root@example.org", "Str0ng-test-pass!")
        self.assertTrue(su.is_lep_admin)

    def test_role_helpers_respect_is_active(self):
        officer = make_user(role=Role.COUNTRY_OFFICER, country=self.country, is_active=False)
        self.assertFalse(officer.is_country_scoped)
        admin = make_user(role=Role.COUNTRY_ADMIN, country=self.country)
        self.assertTrue(admin.is_country_admin and admin.is_country_scoped)
