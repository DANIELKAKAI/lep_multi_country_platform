import datetime

from rest_framework import status
from rest_framework.test import APITestCase

from core.testing import TenantFixtureMixin, make_record

from .models import AuditEvent, OperationalRecord

URL = "/api/v1/records/"


class RecordReadApiTests(TenantFixtureMixin, APITestCase):
    def test_officer_sees_only_own_country_records(self):
        body = self.as_user(self.wes_officer).get(URL).json()
        self.assertEqual(body["count"], 3)
        self.assertTrue(all(r["country"]["code"] == "WES" for r in body["results"]))

    def test_country_filter_cannot_widen_scope(self):
        body = self.as_user(self.wes_officer).get(URL, {"country": self.ess.pk}).json()
        self.assertEqual(body["count"], 0)

    def test_other_country_record_detail_is_404(self):
        response = self.as_user(self.wes_officer).get(f"{URL}{self.ess_records[0].pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_malformed_id_is_404(self):
        self.assertEqual(self.as_user(self.wes_officer).get(f"{URL}not-a-uuid/").status_code, 404)

    def test_lep_admin_sees_all_and_can_filter(self):
        client = self.as_user(self.lep_admin)
        self.assertEqual(client.get(URL).json()["count"], 6)
        self.assertEqual(client.get(URL, {"country_code": "ess"}).json()["count"], 2)
        self.assertEqual(client.get(URL, {"status": ["enrolled"]}).json()["count"], 1)
        prefix = self.wes_records[0].beneficiary_reference[:6]
        self.assertGreaterEqual(client.get(URL, {"search": prefix}).json()["count"], 1)

    def test_date_range_filter_and_ordering(self):
        old = make_record(self.wes, registration_date=datetime.date.today() - datetime.timedelta(days=100))
        client = self.as_user(self.wes_officer)
        cutoff = (datetime.date.today() - datetime.timedelta(days=50)).isoformat()
        body = client.get(URL, {"registered_to": cutoff}).json()
        self.assertEqual([r["id"] for r in body["results"]], [str(old.pk)])
        body = client.get(URL, {"ordering": "registration_date"}).json()
        self.assertEqual(body["results"][0]["id"], str(old.pk))

    def test_pagination_shape_and_cap(self):
        body = self.as_user(self.lep_admin).get(URL, {"page_size": 2}).json()
        self.assertEqual((body["page_size"], body["total_pages"], len(body["results"])), (2, 3, 2))
        body = self.as_user(self.lep_admin).get(URL, {"page_size": 10_000}).json()
        self.assertEqual(body["page_size"], 100)


class RecordCreateApiTests(TenantFixtureMixin, APITestCase):
    def payload(self, for_country, **overrides):
        data = {
            "beneficiary_reference": "new-0001",
            "district": for_country.districts.first().pk,
            "program": for_country.programs.first().pk,
            "registration_date": datetime.date.today().isoformat(),
        }
        data.update(overrides)
        return data

    def test_officer_creates_record_in_own_country(self):
        response = self.as_user(self.wes_officer).post(URL, self.payload(self.wes), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        body = response.json()
        self.assertEqual(body["beneficiary_reference"], "NEW-0001")  # normalised
        self.assertEqual(body["country"]["code"], "WES")
        self.assertEqual(body["status"], "registered")
        self.assertTrue(response["Location"].endswith(f"/api/v1/records/{body['id']}/"))
        event = AuditEvent.objects.get(target_id=body["id"])
        self.assertEqual((event.action, event.actor_id), ("record.created", self.wes_officer.pk))

    def test_initial_status_comes_from_country_workflow(self):
        response = self.as_user(self.ult_admin).post(URL, self.payload(self.ult), format="json")
        self.assertEqual(response.json()["status"], "enrolled")

    def test_status_in_payload_is_ignored(self):
        response = self.as_user(self.wes_officer).post(URL, self.payload(self.wes, status="graduated"), format="json")
        self.assertEqual(response.json()["status"], "registered")

    def test_lep_admin_is_read_only(self):
        response = self.as_user(self.lep_admin).post(URL, self.payload(self.wes), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cannot_create_in_another_country(self):
        response = self.as_user(self.wes_officer).post(
            URL, self.payload(self.wes, country=self.ess.pk), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(OperationalRecord.objects.filter(beneficiary_reference="NEW-0001").exists())

    def test_other_countrys_district_looks_nonexistent(self):
        response = self.as_user(self.wes_officer).post(
            URL, self.payload(self.wes, district=self.ess.districts.first().pk), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("does not exist", str(response.json()["error"]["details"]["district"]))

    def test_validation_errors(self):
        client = self.as_user(self.wes_officer)
        cases = {
            "registration_date": (datetime.date.today() + datetime.timedelta(days=2)).isoformat(),
            "beneficiary_reference": "x!",
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                response = client.post(URL, self.payload(self.wes, **{field: value}), format="json")
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.json()["error"]["code"], "validation_error")
                self.assertIn(field, response.json()["error"]["details"])

    def test_backdating_limit(self):
        old = (datetime.date.today() - datetime.timedelta(days=400)).isoformat()
        response = self.as_user(self.wes_officer).post(
            URL, self.payload(self.wes, registration_date=old), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_required_fields(self):
        response = self.as_user(self.wes_officer).post(URL, {}, format="json")
        details = response.json()["error"]["details"]
        self.assertEqual(set(details), {"beneficiary_reference", "program", "registration_date"})

    def test_district_required_by_country_config(self):
        response = self.as_user(self.wes_officer).post(URL, self.payload(self.wes, district=None), format="json")
        self.assertIn("district", response.json()["error"]["details"])
        self.ult.config.require_district = False
        self.ult.config.save()
        response = self.as_user(self.ult_admin).post(URL, self.payload(self.ult, district=None), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_duplicate_reference_is_409(self):
        client = self.as_user(self.wes_officer)
        client.post(URL, self.payload(self.wes), format="json")
        response = client.post(URL, self.payload(self.wes), format="json")
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        # Same reference in another country is fine.
        response = self.as_user(self.ess_officer).post(URL, self.payload(self.ess), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_country_custom_fields_enforced(self):
        client = self.as_user(self.ess_officer)
        bad = client.post(URL, self.payload(self.ess, extra_data={"household_size": 99}), format="json")
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("extra_data", bad.json()["error"]["details"])
        unknown = client.post(URL, self.payload(self.ess, extra_data={"salary": 1}), format="json")
        self.assertEqual(unknown.status_code, status.HTTP_400_BAD_REQUEST)
        ok = client.post(URL, self.payload(self.ess, extra_data={"household_size": 5}), format="json")
        self.assertEqual(ok.json()["extra_data"], {"household_size": 5})

    def test_records_are_not_editable_or_deletable(self):
        record = self.wes_records[0]
        client = self.as_user(self.wes_admin)
        self.assertEqual(client.patch(f"{URL}{record.pk}/", {"status": "graduated"}).status_code, 405)
        self.assertEqual(client.delete(f"{URL}{record.pk}/").status_code, 405)


class RecordTransitionApiTests(TenantFixtureMixin, APITestCase):
    def transition(self, user, record, **data):
        return self.as_user(user).post(f"{URL}{record.pk}/transition/", data, format="json")

    def test_valid_transition_is_applied_and_audited(self):
        record = self.wes_records[0]
        response = self.transition(self.wes_officer, record, status="verified", note="ID checked")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["status"], "verified")
        event = AuditEvent.objects.get(action="record.status_changed", target_id=str(record.pk))
        self.assertEqual(event.metadata, {"from": "registered", "to": "verified", "note": "ID checked"})

    def test_invalid_transition_rejected(self):
        response = self.transition(self.wes_officer, self.wes_records[0], status="graduated")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Allowed", str(response.json()["error"]["details"]))

    def test_officer_cannot_exit_but_admin_can(self):
        record = self.wes_records[1]
        self.assertEqual(self.transition(self.wes_officer, record, status="exited").status_code, 400)
        self.assertEqual(self.transition(self.wes_admin, record, status="exited").status_code, 200)

    def test_cross_country_transition_is_404(self):
        response = self.transition(self.wes_admin, self.ess_records[0], status="verified")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_lep_admin_cannot_transition(self):
        response = self.transition(self.lep_admin, self.wes_records[0], status="verified")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_household_workflow_collects_data_during_transition(self):
        record = self.ess_records[0]
        self.assertEqual(self.transition(self.ess_officer, record, status="verified").status_code, 200)
        blocked = self.transition(self.ess_officer, record, status="enrolled")
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)
        ok = self.transition(self.ess_officer, record, status="enrolled", extra_data={"household_size": 4})
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(ok.json()["extra_data"], {"household_size": 4})
