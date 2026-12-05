import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import database as db
import main


class AuthAdminTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "user_data.db")
        self.db_path_patch = patch.object(db, "USER_DB_PATH", self.db_path)
        self.db_path_patch.start()
        db.init_user_db()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.db_path_patch.stop()
        self.temp_dir.cleanup()

    def test_default_admin_and_login(self):
        # Admin login
        res = self.client.post("/api/auth/login", json={
            "username": "admin",
            "password": "admin123"
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["user"]["role"], "admin")
        self.assertEqual(data["user"]["username"], "admin")
        self.assertIn("token", data)

    def test_user_registration_and_isolation(self):
        # Register user1
        res1 = self.client.post("/api/auth/register", json={
            "username": "user1",
            "password": "password123",
            "display_name": "Người Học 1"
        })
        self.assertEqual(res1.status_code, 200)
        token1 = res1.json()["token"]

        # Register user2
        res2 = self.client.post("/api/auth/register", json={
            "username": "user2",
            "password": "password456",
            "display_name": "Người Học 2"
        })
        self.assertEqual(res2.status_code, 200)
        token2 = res2.json()["token"]

        # User1 adds a word
        self.client.post(
            "/api/vocab",
            json={"word": "serendipity", "meaning": "may mắn bất ngờ", "initial_delay": 10},
            headers={"Authorization": f"Bearer {token1}"}
        )

        # User2 lists words - should NOT see serendipity
        u2_words = self.client.get(
            "/api/vocab",
            headers={"Authorization": f"Bearer {token2}"}
        ).json()
        self.assertEqual(len(u2_words), 0)

        # User1 lists words - should see serendipity
        u1_words = self.client.get(
            "/api/vocab",
            headers={"Authorization": f"Bearer {token1}"}
        ).json()
        self.assertEqual(len(u1_words), 1)
        self.assertEqual(u1_words[0]["word"], "serendipity")

    def test_admin_permissions(self):
        # Login as normal user
        res_user = self.client.post("/api/auth/register", json={
            "username": "learner",
            "password": "password123"
        })
        user_token = res_user.json()["token"]

        # Normal user cannot access admin users endpoint
        forbidden = self.client.get(
            "/api/admin/users",
            headers={"Authorization": f"Bearer {user_token}"}
        )
        self.assertEqual(forbidden.status_code, 403)

        # Login as admin
        res_admin = self.client.post("/api/auth/login", json={
            "username": "admin",
            "password": "admin123"
        })
        admin_token = res_admin.json()["token"]

        # Admin can access admin users endpoint
        users_res = self.client.get(
            "/api/admin/users",
            headers={"Authorization": f"Bearer {admin_token}"}
        )
        self.assertEqual(users_res.status_code, 200)
        users = users_res.json()
        usernames = [u["username"] for u in users]
        self.assertIn("admin", usernames)
        self.assertIn("learner", usernames)

        # Admin creates new user
        new_res = self.client.post(
            "/api/admin/users",
            json={"username": "learner2", "password": "pass", "role": "user", "display_name": "L2"},
            headers={"Authorization": f"Bearer {admin_token}"}
        )
        self.assertEqual(new_res.status_code, 200)

        # Admin promotes learner to admin
        learner_id = [u["id"] for u in users if u["username"] == "learner"][0]
        role_res = self.client.put(
            f"/api/admin/users/{learner_id}/role",
            json={"role": "admin"},
            headers={"Authorization": f"Bearer {admin_token}"}
        )
        self.assertEqual(role_res.status_code, 200)

        # Now learner has admin role
        learner_me = self.client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {user_token}"}
        ).json()
        self.assertEqual(learner_me["user"]["role"], "admin")

    def test_admin_can_upload_dictionary_from_admin_page(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="formAdminUploadDict"', page.text)
        self.assertIn('for="adminDictFileInput"', page.text)
        self.assertIn('id="adminDictFileInput"', page.text)

        login = self.client.post("/api/auth/login", json={
            "username": "admin",
            "password": "admin123"
        })
        admin_token = login.json()["token"]
        response = self.client.post(
            "/api/admin/dictionary/upload",
            files={"file": ("words.csv", "word,meaning,pronounce\nresilient,kiên cường,rɪˈzɪliənt\n".encode("utf-8"), "text/csv")},
            headers={"Authorization": f"Bearer {admin_token}"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["imported"], 1)
        self.assertEqual(db.lookup_in_dict("resilient")["description"], "kiên cường")

    def test_synonym_antonym_feature_is_available_in_main_app(self):
        with patch.object(main.nlp, "get_synonyms_antonyms", return_value=(["glad"], ["sad"])) as lookup:
            response = self.client.get("/api/chuc-nang-2?word=%20Happy%20")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "word": "happy",
            "found": True,
            "synonyms": ["glad"],
            "antonyms": ["sad"],
        })
        lookup.assert_called_once_with("happy", max_items=5)

    def test_synonym_antonym_page_is_served_by_main_app(self):
        response = self.client.get("/chuc-nang-2")

        self.assertEqual(response.status_code, 200)
        self.assertIn("/api/chuc-nang-2", response.text)


if __name__ == "__main__":
    unittest.main()
