from rest_framework import status
from rest_framework.test import APITestCase

from core.testing import TenantFixtureMixin

from .models import Role, User

URL = "/api/v1/users/"
GOOD_PASSWORD = "c0rrect-Horse-battery"


class UserListApiTests(TenantFixtureMixin, APITestCase):
    def test_lep_admin_lists_everyone(self):
        body = self.as_user(self.lep_admin).get(URL, {"page_size": 100}).json()
        self.assertEqual(body["count"], User.objects.count())

    def test_country_admin_lists_only_own_country_staff(self):
        body = self.as_user(self.wes_admin).get(URL).json()
        self.assertEqual({u["username"] for u in body["results"]}, {"wes_admin", "wes_officer"})

    def test_officer_cannot_list_users(self):
        self.assertEqual(self.as_user(self.wes_officer).get(URL).status_code, status.HTTP_403_FORBIDDEN)

    def test_country_admin_cannot_fetch_other_country_user(self):
        response = self.as_user(self.wes_admin).get(f"{URL}{self.ess_officer.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_password_never_returned_and_filters_work(self):
        body = self.as_user(self.lep_admin).get(URL, {"role": "country_admin"}).json()
        self.assertEqual({u["username"] for u in body["results"]}, {"wes_admin", "ult_admin"})
        self.assertNotIn("password", body["results"][0])

    def test_me_endpoint(self):
        body = self.as_user(self.ess_officer).get("/api/v1/me/").json()
        self.assertEqual(body["country_code"], "ESS")
        self.assertEqual(body["role"], "country_officer")


class UserCreateApiTests(TenantFixtureMixin, APITestCase):
    def payload(self, **overrides):
        data = {"username": "new_officer", "password": GOOD_PASSWORD, "role": Role.COUNTRY_OFFICER}
        data.update(overrides)
        return data

    def test_country_admin_creates_officer_in_own_country(self):
        response = self.as_user(self.wes_admin).post(URL, self.payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(response.json()["country_code"], "WES")
        self.assertTrue(User.objects.get(username="new_officer").check_password(GOOD_PASSWORD))

    def test_country_admin_cannot_create_in_other_country(self):
        response = self.as_user(self.wes_admin).post(URL, self.payload(country=self.ess.pk), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_country_admin_cannot_escalate_to_lep_admin(self):
        response = self.as_user(self.wes_admin).post(URL, self.payload(role=Role.LEP_ADMIN), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(User.objects.filter(username="new_officer").exists())

    def test_weak_password_rejected(self):
        response = self.as_user(self.wes_admin).post(URL, self.payload(password="password"), format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", response.json()["error"]["details"])

    def test_lep_admin_role_country_consistency(self):
        client = self.as_user(self.lep_admin)
        bad = client.post(URL, self.payload(), format="json")  # officer without country
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        bad = client.post(URL, self.payload(role=Role.LEP_ADMIN, country=self.wes.pk), format="json")
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        ok = client.post(URL, self.payload(country=self.ult.pk), format="json")
        self.assertEqual(ok.status_code, status.HTTP_201_CREATED)

    def test_officer_cannot_create_users(self):
        response = self.as_user(self.wes_officer).post(URL, self.payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
