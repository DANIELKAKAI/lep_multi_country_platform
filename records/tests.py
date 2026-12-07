from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.models import Role
from core.testing import make_country, make_record, make_user

from .workflows import RecordStatus, get_workflow, workflow_choices


class RecordIntegrityTests(TestCase):
    def setUp(self):
        self.wes = make_country("WES")
        self.ess = make_country("ESS")

    def test_reference_unique_within_country_only(self):
        make_record(self.wes, reference="REF-0001")
        make_record(self.ess, reference="REF-0001")
        with transaction.atomic(), self.assertRaises(IntegrityError):
            make_record(self.wes, reference="REF-0001")

    def test_cannot_attach_other_countrys_district_or_program(self):
        with self.assertRaises(ValidationError):
            make_record(self.wes, district=self.ess.districts.first())
        with self.assertRaises(ValidationError):
            make_record(self.wes, program=self.ess.programs.first())


class WorkflowTests(TestCase):
    def setUp(self):
        country = make_country("WES")
        self.officer = make_user(Role.COUNTRY_OFFICER, country)
        self.admin = make_user(Role.COUNTRY_ADMIN, country)

    def test_registry_lists_all_workflows(self):
        keys = {key for key, _ in workflow_choices()}
        self.assertEqual(keys, {"standard", "household_verification", "direct_enrolment"})
        with self.assertRaises(ValidationError):
            get_workflow("nope")

    def test_standard_transitions(self):
        wf = get_workflow("standard")
        wf.validate_transition(current="registered", target="verified", user=self.officer, extra_data={})
        with self.assertRaises(ValidationError):
            wf.validate_transition(current="registered", target="graduated", user=self.officer, extra_data={})
        with self.assertRaises(ValidationError):  # terminal
            wf.validate_transition(current="exited", target="registered", user=self.admin, extra_data={})

    def test_exit_is_admin_only(self):
        wf = get_workflow("standard")
        with self.assertRaises(ValidationError):
            wf.validate_transition(current="registered", target="exited", user=self.officer, extra_data={})
        wf.validate_transition(current="registered", target="exited", user=self.admin, extra_data={})

    def test_household_workflow_requires_household_size_to_enrol(self):
        wf = get_workflow("household_verification")
        with self.assertRaises(ValidationError):
            wf.validate_transition(current="verified", target="enrolled", user=self.officer, extra_data={})
        wf.validate_transition(
            current="verified", target="enrolled", user=self.officer, extra_data={"household_size": 3}
        )
        self.assertIn(RecordStatus.SUSPENDED, wf.statuses())

    def test_direct_enrolment_starts_enrolled(self):
        wf = get_workflow("direct_enrolment")
        self.assertEqual(wf.initial_status, RecordStatus.ENROLLED)
        self.assertNotIn(RecordStatus.VERIFIED, wf.statuses())
