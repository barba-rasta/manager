from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from license_client import LicenseValidationError, verification_url, verify_license
from key_store import KeyStore
from protect_installer import GATE_MARKER, protect_installer
from server_api import create_app
from werkzeug.serving import make_server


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

    def test_public_license_verification_returns_only_validity(self) -> None:
        created = self.store.generate()
        response = self.client.post("/v1/license/verify", json={"key": created["key"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"valid": True})

        self.store.revoke(created["key"])
        revoked = self.client.post("/v1/license/verify", json={"key": created["key"]})
        self.assertEqual(revoked.status_code, 200)
        self.assertEqual(revoked.get_json(), {"valid": False})

    def test_public_license_verification_rejects_missing_key(self) -> None:
        response = self.client.post("/v1/license/verify", json={})
        self.assertEqual(response.status_code, 400)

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


class LicenseClientTests(unittest.TestCase):
    def test_live_local_api_accepts_active_key_and_rejects_unknown_key(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = KeyStore(Path(temp_dir) / "license-server.sqlite3")
            created = store.generate()
            server = make_server("127.0.0.1", 0, create_app(store, "test-token"))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                api_url = f"http://127.0.0.1:{server.server_port}"
                self.assertTrue(verify_license(api_url, created["key"]))
                self.assertFalse(verify_license(api_url, "ADM-NOT-A-VALID-LICENSE"))
            finally:
                server.shutdown()
                worker.join(timeout=5)
                server.server_close()

    def test_verification_url_appends_route_to_https_base(self) -> None:
        self.assertEqual(
            verification_url("https://licenses.example.test/manager/"),
            "https://licenses.example.test/manager/v1/license/verify",
        )
        self.assertEqual(
            verification_url("http://127.0.0.1:2000"),
            "http://127.0.0.1:2000/v1/license/verify",
        )

    def test_external_http_and_url_credentials_are_rejected(self) -> None:
        with self.assertRaises(LicenseValidationError):
            verification_url("http://licenses.example.test")
        with self.assertRaises(LicenseValidationError):
            verification_url("https://user:password@licenses.example.test")

    def test_verify_sends_license_in_json_and_accepts_valid_response(self) -> None:
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"valid":true}'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response

        with patch("license_client.build_opener", return_value=opener):
            self.assertTrue(verify_license("https://licenses.example.test", "ADM-TEST"))

        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://licenses.example.test/v1/license/verify")
        self.assertEqual(json.loads(request.data), {"key": "ADM-TEST"})
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 10)

    def test_verify_rejects_non_boolean_response(self) -> None:
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"valid":1}'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response

        with patch("license_client.build_opener", return_value=opener):
            with self.assertRaises(LicenseValidationError):
                verify_license("https://licenses.example.test", "ADM-TEST")


class ProtectedInstallerTests(unittest.TestCase):
    def test_selected_shell_installer_is_copied_with_embedded_gate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "custom-install.sh"
            original = b'#!/bin/sh\nprintf \'original\\n\'\n'
            source.write_bytes(original)
            source.chmod(0o751)

            protected = protect_installer(source, api_url="http://127.0.0.1:2000")
            protected_bytes = protected.read_bytes()

            self.assertEqual(protected.name, "custom-install.protected.sh")
            self.assertEqual(source.read_bytes(), original)
            self.assertTrue(protected_bytes.startswith(b"#!/bin/sh\n" + GATE_MARKER.encode() + b"\n"))
            self.assertTrue(protected_bytes.endswith(original.split(b"\n", 1)[1]))
            self.assertEqual(protected.stat().st_mode & 0o777, 0o751)
            with self.assertRaises(FileExistsError):
                protect_installer(source)

    def test_non_shell_and_duplicate_protection_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            non_shell = root / "installer.py"
            non_shell.write_text("#!/usr/bin/env python3\nprint('no')\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                protect_installer(non_shell)

            source = root / "install.sh"
            source.write_text("#!/bin/bash\necho install\n", encoding="utf-8")
            protected = protect_installer(source)
            with self.assertRaises(ValueError):
                protect_installer(protected)

    def _run_protected_installer(self, active_license: bool) -> tuple[subprocess.CompletedProcess[str], Path]:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        store = KeyStore(root / "license-server.sqlite3")
        key = store.generate()["key"] if active_license else "ADM-NOT-A-VALID-LICENSE"
        server = make_server("127.0.0.1", 0, create_app(store, "test-token"))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)

        source = root / "selected.sh"
        marker = root / "body-ran.txt"
        source.write_text('#!/bin/sh\nprintf "ran" > "$TEST_INSTALLER_MARKER"\n', encoding="utf-8")
        source.chmod(0o755)
        api_url = f"http://127.0.0.1:{server.server_port}"
        protected = protect_installer(source, api_url=api_url)
        env = os.environ.copy()
        env["MANAGER_LICENSE_API_URL"] = api_url
        env["MANAGER_LICENSE_KEY"] = key
        env["TEST_INSTALLER_MARKER"] = str(marker)
        result = subprocess.run(
            [str(protected)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return result, marker

    def test_invalid_license_stops_before_selected_installer_body(self) -> None:
        result, marker = self._run_protected_installer(active_license=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(marker.exists())

    def test_valid_license_runs_selected_installer_body(self) -> None:
        result, marker = self._run_protected_installer(active_license=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(encoding="utf-8"), "ran")


if __name__ == "__main__":
    unittest.main()
