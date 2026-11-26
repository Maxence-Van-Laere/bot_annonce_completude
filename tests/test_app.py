import importlib
import os
import re
import tempfile
import unittest

from cryptography.fernet import Fernet


_data_dir = tempfile.TemporaryDirectory()
os.environ["ADMIN_PASSWORD"] = "test-admin-password"
os.environ["APP_SECRET_KEY"] = "test-app-secret-key"
os.environ["CONFIG_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["DATA_DIR"] = _data_dir.name

web = importlib.import_module("app")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        web.store.path.unlink(missing_ok=True)
        self.client = web.app.test_client()

    def login(self):
        page = self.client.get("/login")
        token = re.search(
            rb'name="csrf_token" type="hidden" value="([^"]+)"', page.data
        ).group(1).decode()
        return self.client.post(
            "/login",
            data={"csrf_token": token, "password": "test-admin-password"},
        )

    def test_dashboard_requires_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_configuration_is_saved_encrypted_and_passwords_are_hidden(self):
        self.assertEqual(self.login().status_code, 302)
        page = self.client.get("/")
        token = re.search(
            rb'name="csrf_token" type="hidden" value="([^"]+)"', page.data
        ).group(1).decode()
        response = self.client.post(
            "/",
            data={
                "csrf_token": token,
                "villes": "Paris, Lyon",
                "email_sender": "sender@example.test",
                "email_password": "mail-secret",
                "email_recipients": "to@example.test",
                "address": "1 rue du test",
                "user_id": "portal-user",
                "user_password": "portal-secret",
                "interval": "20",
            },
        )

        self.assertEqual(response.status_code, 302)
        saved = web.store.load()
        self.assertEqual(saved["EMAIL_PASSWORD"], "mail-secret")
        self.assertEqual(saved["USER_PASSWORD"], "portal-secret")
        self.assertEqual(saved["CHECK_INTERVAL_MINUTES"], 20)
        persisted = web.store.path.read_text(encoding="utf-8")
        self.assertNotIn("mail-secret", persisted)
        self.assertNotIn("portal-secret", persisted)
        self.assertNotIn("portal-user", persisted)

        page = self.client.get("/")
        self.assertNotIn(b"mail-secret", page.data)
        self.assertNotIn(b"portal-secret", page.data)

    def test_invalid_interval_is_not_saved(self):
        self.assertEqual(self.login().status_code, 302)
        page = self.client.get("/")
        token = re.search(
            rb'name="csrf_token" type="hidden" value="([^"]+)"', page.data
        ).group(1).decode()
        response = self.client.post(
            "/",
            data={
                "csrf_token": token,
                "villes": "Paris",
                "email_sender": "sender@example.test",
                "email_recipients": "to@example.test",
                "address": "1 rue du test",
                "user_id": "portal-user",
                "interval": "1",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(web.store.path.exists())


if __name__ == "__main__":
    unittest.main()
