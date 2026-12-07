from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.testing import make_country

from .customization import clean_extra_data, validate_field_definitions
from .models import Country, CountryConfiguration, District

FIELDS = [
    {"key": "household_size", "type": "integer", "required": True, "min": 1, "max": 30},
    {"key": "livelihood", "type": "choice", "options": ["farming", "fishing"]},
    {"key": "has_disability", "type": "boolean"},
    {"key": "visit_date", "type": "date"},
    {"key": "notes", "type": "string"},
]


class CustomFieldDefinitionTests(TestCase):
    def test_valid_definitions_pass(self):
        validate_field_definitions(FIELDS)

    def test_rejects_bad_definitions(self):
        bad_cases = [
            "not-a-list",
            [{"key": "Bad Key", "type": "string"}],
            [{"key": "a", "type": "string"}, {"key": "a", "type": "string"}],
            [{"key": "a", "type": "money"}],
            [{"key": "a", "type": "choice", "options": []}],
            [{"key": "a", "type": "string", "sql": "drop"}],
        ]
        for case in bad_cases:
            with self.subTest(case=case), self.assertRaises(ValidationError):
                validate_field_definitions(case)


class CleanExtraDataTests(TestCase):
    def test_valid_data_is_cleaned(self):
        cleaned = clean_extra_data(
            FIELDS, {"household_size": 4, "livelihood": "fishing", "visit_date": "2026-01-05", "notes": " hi "}
        )
        self.assertEqual(cleaned["household_size"], 4)
        self.assertEqual(cleaned["notes"], "hi")

    def test_required_unknown_and_type_errors(self):
        with self.assertRaises(ValidationError) as ctx:
            clean_extra_data(FIELDS, {"livelihood": "mining", "household_size": "4", "rogue": 1})
        message = str(ctx.exception)
        self.assertIn("rogue: Unknown field", message)
        self.assertIn("livelihood", message)
        self.assertIn("household_size: Value must be an integer", message)

    def test_range_and_bool_checks(self):
        for data in ({"household_size": 0}, {"household_size": 31}, {"household_size": 2, "has_disability": "yes"},
                     {"household_size": 2, "visit_date": "05/01/2026"}):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                clean_extra_data(FIELDS, data)

    def test_non_object_rejected(self):
        with self.assertRaises(ValidationError):
            clean_extra_data([], ["a"])


class CountryModelTests(TestCase):
    def test_federated_country_requires_api_details(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Country.objects.create(code="ESS", name="Essos", deployment_mode="federated")
        Country.objects.create(
            code="ESS", name="Essos", deployment_mode="federated",
            api_base_url="https://essos.example.org", api_credential_ref="LEP_ESSOS_TOKEN",
        )

    def test_district_code_unique_per_country_only(self):
        wes, ess = make_country("WES"), make_country("ESS")
        District.objects.create(country=ess, code="KL", name="Kings Landing")
        District.objects.create(country=wes, code="KL", name="Kings Landing")  # other country: fine
        with transaction.atomic(), self.assertRaises(IntegrityError):
            District.objects.create(country=wes, code="KL", name="Other")

    def test_configuration_validation(self):
        country = make_country("ULT")
        config = country.config
        config.workflow_key = "does-not-exist"
        with self.assertRaises(ValidationError):
            config.full_clean()
        config.workflow_key = "standard"
        config.beneficiary_reference_pattern = "([unclosed"
        with self.assertRaises(ValidationError):
            config.full_clean()

    def test_get_config_falls_back_to_defaults(self):
        country = Country.objects.create(code="NEW", name="Newland")
        self.assertIsInstance(country.get_config(), CountryConfiguration)
        self.assertEqual(country.get_config().workflow_key, "standard")
