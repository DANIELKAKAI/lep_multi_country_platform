from rest_framework import status
from rest_framework.test import APITestCase

from core.testing import TenantFixtureMixin

URL = "/api/v1/countries/"


class CountryApiTests(TenantFixtureMixin, APITestCase):
    def test_requires_authentication(self):
        self.assertEqual(self.client.get(URL).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_lep_admin_sees_all_countries(self):
        body = self.as_user(self.lep_admin).get(URL).json()
        self.assertEqual(body["count"], 3)
        self.assertEqual([c["code"] for c in body["results"]], ["ESS", "ULT", "WES"])

    def test_country_user_sees_only_own_country(self):
        body = self.as_user(self.ess_officer).get(URL).json()
        self.assertEqual([c["code"] for c in body["results"]], ["ESS"])

    def test_other_country_detail_is_404_not_403(self):
        response = self.as_user(self.wes_officer).get(f"{URL}{self.ess.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json()["error"]["code"], "not_found")

    def test_detail_exposes_configuration_for_form_building(self):
        body = self.as_user(self.ess_officer).get(f"{URL}{self.ess.pk}/").json()
        self.assertEqual(body["configuration"]["workflow"]["key"], "household_verification")
        self.assertIn("suspended", body["configuration"]["workflow"]["statuses"])
        self.assertEqual(body["configuration"]["custom_fields"][0]["key"], "household_size")
        self.assertEqual(len(body["districts"]), 1)
        self.assertNotIn("api_credential_ref", body)

    def test_unassigned_user_is_forbidden(self):
        self.assertEqual(self.as_user(self.unassigned).get(URL).status_code, status.HTTP_403_FORBIDDEN)

    def test_search_and_filter(self):
        client = self.as_user(self.lep_admin)
        self.assertEqual(client.get(URL, {"search": "ulth"}).json()["count"], 1)
        self.assertEqual(client.get(URL, {"deployment_mode": "federated"}).json()["count"], 0)

    def test_read_only(self):
        response = self.as_user(self.lep_admin).post(URL, {"code": "NEW", "name": "New"})
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
