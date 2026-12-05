import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

import database as db
import main


class VocabLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "user_data.db")
        self.db_path_patch = patch.object(db, "USER_DB_PATH", self.db_path)
        self.db_path_patch.start()

    def tearDown(self):
        self.db_path_patch.stop()
        self.temp_dir.cleanup()

    def test_lookup_returns_none_when_dictionary_database_is_empty(self):
        dict_path = os.path.join(self.temp_dir.name, "dict_hh.db")
        open(dict_path, "wb").close()

        with patch.object(db, "DICT_DB_PATH", dict_path):
            self.assertIsNone(db.lookup_in_dict("resilient"))

    def test_lookup_fails_explicitly_when_dictionary_database_is_missing(self):
        dict_path = os.path.join(self.temp_dir.name, "missing.db")

        with patch.object(db, "DICT_DB_PATH", dict_path):
            with self.assertRaisesRegex(FileNotFoundError, "Offline dictionary database not found"):
                db.lookup_in_dict("resilient")

    def test_lookup_falls_back_when_custom_entry_has_no_meaning(self):
        db.init_user_db()
        user_conn = db.get_user_connection()
        user_conn.execute("""
            INSERT INTO custom_dict (word, description, html, created_at)
            VALUES ('dog', '', '', '2026-01-01T00:00:00+00:00')
        """)
        user_conn.commit()
        user_conn.close()

        dict_path = os.path.join(self.temp_dir.name, "dict_hh.db")
        dict_conn = sqlite3.connect(dict_path)
        dict_conn.execute("""
            CREATE TABLE av (
                word TEXT,
                pronounce TEXT,
                description TEXT,
                html TEXT
            )
        """)
        dict_conn.execute(
            "INSERT INTO av (word, pronounce, description, html) VALUES (?, ?, ?, ?)",
            ("dog", "/dɔg/", "danh từ: chó", ""),
        )
        dict_conn.commit()
        dict_conn.close()

        with patch.object(db, "DICT_DB_PATH", dict_path):
            result = db.lookup_in_dict("dog")

        self.assertEqual(result["description"], "danh từ: chó")

    def test_new_words_move_to_review_after_flashcard_and_require_manual_mastery(self):
        db.init_user_db()
        vocab_id = db.add_or_update_vocab("resilient", "kiên cường", initial_delay_seconds=3600)
        self.assertEqual(db.get_vocab_by_id(vocab_id)["status"], "new")

        for _ in range(5):
            reviewed = db.process_flashcard_review(vocab_id, "easy")
            self.assertEqual(reviewed["status"], "learning")

        self.assertTrue(db.set_vocab_mastery(vocab_id, True))
        mastered = db.get_vocab_by_id(vocab_id)
        self.assertEqual(mastered["status"], "mastered")

        self.assertTrue(db.set_vocab_mastery(vocab_id, False))
        needs_review = db.get_vocab_by_id(vocab_id)
        self.assertEqual(needs_review["status"], "learning")
        self.assertLessEqual(
            datetime.fromisoformat(needs_review["next_review"]),
            datetime.now(timezone.utc),
        )

    def test_existing_database_is_migrated_without_losing_words(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE vocab_words (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT UNIQUE NOT NULL,
                meaning TEXT NOT NULL,
                pronounce TEXT,
                example TEXT,
                synonyms TEXT DEFAULT '[]',
                antonyms TEXT DEFAULT '[]',
                status TEXT DEFAULT 'learning',
                repetition INTEGER DEFAULT 0,
                interval INTEGER DEFAULT 1,
                ease_factor REAL DEFAULT 2.5,
                next_review TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_reviewed TEXT,
                review_count INTEGER DEFAULT 0,
                correct_count INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            INSERT INTO vocab_words (word, meaning, next_review, created_at)
            VALUES ('legacy', 'từ cũ', '2026-01-01T00:00:00+00:00', '2025-01-01T00:00:00+00:00')
        """)
        conn.commit()
        conn.close()

        db.init_user_db()

        legacy_word = db.get_vocab_by_word("legacy")
        self.assertEqual(legacy_word["meaning"], "từ cũ")
        self.assertEqual(legacy_word["status"], "new")

        conn = db.get_user_connection()
        conn.execute("UPDATE vocab_words SET status = 'learning' WHERE word = 'legacy'")
        conn.commit()
        conn.close()
        db.init_user_db()
        self.assertEqual(db.get_vocab_by_word("legacy")["status"], "learning")

    def test_api_filters_lifecycle_and_quiz_includes_all_mastered_words(self):
        with patch.object(db, "USER_DB_PATH", self.db_path):
            with TestClient(main.app) as client:
                created = client.post("/api/vocab", json={
                    "word": "resilient",
                    "meaning": "kiên cường",
                    "initial_delay": 3600,
                }).json()
                vocab_id = created["id"]
                new_words = client.get("/api/vocab?status=new")
                self.assertEqual([word["id"] for word in new_words.json()], [vocab_id])

                flashcard = client.post(
                    f"/api/flashcards/{vocab_id}/review",
                    json={"quality": "good"},
                )
                self.assertEqual(flashcard.status_code, 200)
                self.assertEqual(flashcard.json()["status"], "learning")
                self.assertEqual(client.get("/api/quiz").json(), [])

                mastery = client.put(
                    f"/api/vocab/{vocab_id}/mastery",
                    json={"mastered": True},
                )
                self.assertEqual(mastery.status_code, 200)
                quiz = client.get("/api/quiz")
                self.assertEqual([word["id"] for word in quiz.json()], [vocab_id])
                self.assertEqual(client.get("/api/due").json(), [])

                db.set_vocab_mastery(vocab_id, False)
                needs_review = client.get("/api/vocab?status=learning")
                self.assertEqual([word["id"] for word in needs_review.json()], [vocab_id])
                invalid = client.get("/api/vocab?status=unknown")
                self.assertEqual(invalid.status_code, 422)


if __name__ == "__main__":
    unittest.main()
