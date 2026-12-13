from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from key_store import KeyStore
from server_api import create_app


class KeyStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "keys.sqlite3"
        self.store = KeyStore(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_generate_and_verify_key_without_storing_plaintext(self) -> None:
        created = self.store.generate(30)
        self.assertTrue(created["key"].startswith("ADM-"))
        self.assertEqual(self.store.verify(created["key"])["status"], "active")
        with sqlite3.connect(self.db_path) as connection:
            values = [row[0] for row in connection.execute("SELECT key_hash, key_prefix FROM keys")]
        self.assertNotIn(created["key"], values)
        self.assertEqual(values[0], hashlib.sha256(created["key"].encode()).hexdigest())

    def test_expiration_and_invalid_duration(self) -> None:
        created = self.store.generate(1)
        with sqlite3.connect(self.db_path) as connection:
            expired_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
            connection.execute(
                "UPDATE keys SET expires_at = ? WHERE key_hash = ?",
                (expired_at, hashlib.sha256(created["key"].encode()).hexdigest()),
            )
        self.assertEqual(self.store.verify(created["key"])["status"], "expired")
        with self.assertRaises(ValueError):
            self.store.generate(0)

    def test_legacy_import_is_safe_and_idempotent(self) -> None:
        future = (date.today() + timedelta(days=10)).isoformat()
        past = (date.today() - timedelta(days=1)).isoformat()
        legacy = Path(self.temp_dir.name) / "old-claves.db"
        legacy.write_text(
            f"ABCDEF12|{future}|activa\n1234ABCD|{past}|activa\nBAD|not-a-date|activa\n",
            encoding="utf-8",
        )
        self.assertEqual(self.store.import_legacy(legacy), {"added": 2, "skipped": 1})
        self.assertEqual(self.store.verify("ABCDEF12")["status"], "active")
        self.assertEqual(self.store.verify("1234ABCD")["status"], "expired")
        self.assertEqual(self.store.import_legacy(legacy), {"added": 0, "skipped": 3})
        self.assertEqual(self.store.list_keys()[0]["key_prefix"], "123")

    def test_revoke_and_stats(self) -> None:
        created = self.store.generate()
        self.assertEqual(self.store.revoke(created["key"]), "revoked")
        self.assertEqual(self.store.verify(created["key"])["status"], "revoked")
        self.assertEqual(self.store.revoke(created["key"]), "already_revoked")
        self.assertEqual(self.store.stats(), {"total": 1, "active": 0, "expired": 0, "revoked": 1})

    def test_list_shows_prefix_only(self) -> None:
        created = self.store.generate()
        item = self.store.list_keys()[0]
        self.assertEqual(item["key_prefix"], created["key"][:12])
        self.assertNotIn(created["key"], str(item))


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = KeyStore(Path(self.temp_dir.name) / "api.sqlite3")
        self.client = create_app(self.store, "test-token-for-unit-tests").test_client()
        self.headers = {"Authorization": "Bearer test-token-for-unit-tests"}

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_health_is_available_without_auth(self) -> None:
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_management_routes_require_auth(self) -> None:
        self.assertEqual(self.client.post("/v1/keys").status_code, 401)
        self.assertEqual(self.client.post("/v1/keys", headers={"Authorization": "Bearer wrong"}).status_code, 401)

    def test_generate_verify_revoke_flow(self) -> None:
        response = self.client.post("/v1/keys", headers=self.headers, json={"expires_in_days": 5})
        self.assertEqual(response.status_code, 201)
        key = response.get_json()["key"]
        verify = self.client.post("/v1/keys/verify", headers=self.headers, json={"key": key})
        self.assertEqual(verify.status_code, 200)
        self.assertTrue(verify.get_json()["valid"])
        revoke = self.client.delete("/v1/keys", headers=self.headers, json={"key": key})
        self.assertEqual(revoke.status_code, 200)
        self.assertEqual(
            self.client.post("/v1/keys/verify", headers=self.headers, json={"key": key}).status_code,
            404,
        )

    def test_invalid_duration_and_non_object_payload_are_rejected(self) -> None:
        response = self.client.post("/v1/keys", headers=self.headers, json={"expires_in_days": 0})
        self.assertEqual(response.status_code, 400)
        response = self.client.post("/v1/keys", headers=self.headers, json=["not", "an object"])
        self.assertEqual(response.status_code, 400)

    def test_verify_and_revoke_require_key_in_json(self) -> None:
        response = self.client.post("/v1/keys/verify", headers=self.headers, json={})
        self.assertEqual(response.status_code, 400)
        response = self.client.delete("/v1/keys", headers=self.headers, json={"key": None})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
