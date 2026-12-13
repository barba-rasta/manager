"""Almacenamiento seguro y persistente de claves para Manager."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


UTC = timezone.utc


def default_database_path() -> Path:
    configured = os.getenv("MANAGER_DATA_DIR")
    data_dir = Path(configured).expanduser() if configured else Path.home() / ".local" / "share" / "manager"
    return data_dir / "keys.sqlite3"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _to_iso(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat()


def _from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


class KeyStore:
    """Gestiona claves sin guardar su valor legible en la base de datos."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path).expanduser() if db_path else default_database_path()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.db_path.parent.chmod(0o700)
        except OSError:
            pass
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key_hash TEXT NOT NULL UNIQUE,
                    key_prefix TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT
                )"""
            )
        try:
            self.db_path.chmod(0o600)
        except OSError:
            pass

    @staticmethod
    def _hash(key: str) -> str:
        return hashlib.sha256(key.strip().encode("utf-8")).hexdigest()

    def generate(self, ttl_days: int = 30) -> dict[str, str]:
        if not isinstance(ttl_days, int) or isinstance(ttl_days, bool) or not 1 <= ttl_days <= 3650:
            raise ValueError("La duración debe estar entre 1 y 3650 días.")
        now = _utc_now()
        key = "ADM-" + secrets.token_hex(16).upper()
        expires_at = _to_iso(now + timedelta(days=ttl_days))
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO keys (key_hash, key_prefix, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (self._hash(key), key[:12], _to_iso(now), expires_at),
            )
        return {"key": key, "created_at": _to_iso(now), "expires_at": expires_at}

    def import_legacy(self, source_path: str | Path) -> dict[str, int]:
        """Importa filas `clave|YYYY-MM-DD|estado` del administrador Termux anterior."""
        source = Path(source_path).expanduser()
        if source.resolve() == self.db_path.resolve():
            raise ValueError("El archivo de origen no puede ser la base de datos activa.")
        now = _utc_now()
        added = skipped = 0
        with source.open("r", encoding="utf-8", errors="replace") as legacy:
            with self._connection() as connection:
                for raw_line in legacy:
                    parts = raw_line.rstrip("\r\n").split("|")
                    if len(parts) != 3:
                        skipped += 1
                        continue
                    key, raw_expiry, raw_status = (part.strip() for part in parts)
                    try:
                        expiry_date = date.fromisoformat(raw_expiry)
                    except ValueError:
                        skipped += 1
                        continue
                    if not key or len(key) > 200:
                        skipped += 1
                        continue
                    expires_at = _to_iso(datetime.combine(expiry_date, time(23, 59, 59), tzinfo=UTC))
                    status = raw_status.casefold()
                    revoked_at = None if status in {"activa", "active"} else _to_iso(now)
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO keys
                           (key_hash, key_prefix, created_at, expires_at, revoked_at)
                           VALUES (?, ?, ?, ?, ?)""",
                        (self._hash(key), key[:3] if len(key) <= 12 else key[:12], _to_iso(now), expires_at, revoked_at),
                    )
                    if cursor.rowcount:
                        added += 1
                    else:
                        skipped += 1
        return {"added": added, "skipped": skipped}

    def verify(self, key: str) -> dict[str, Any]:
        if not isinstance(key, str):
            return {"status": "invalid", "expires_at": None}
        clean_key = key.strip()
        if not clean_key or len(clean_key) > 200:
            return {"status": "invalid", "expires_at": None}
        with self._connection() as connection:
            row = connection.execute(
                "SELECT expires_at, revoked_at FROM keys WHERE key_hash = ?",
                (self._hash(clean_key),),
            ).fetchone()
        if row is None:
            return {"status": "invalid", "expires_at": None}
        if row["revoked_at"] is not None:
            return {"status": "revoked", "expires_at": row["expires_at"]}
        if _from_iso(row["expires_at"]) <= _utc_now():
            return {"status": "expired", "expires_at": row["expires_at"]}
        return {"status": "active", "expires_at": row["expires_at"]}

    def revoke(self, key: str) -> str:
        if not isinstance(key, str):
            return "not_found"
        clean_key = key.strip()
        if not clean_key or len(clean_key) > 200:
            return "not_found"
        key_hash = self._hash(clean_key)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT revoked_at FROM keys WHERE key_hash = ?", (key_hash,)
            ).fetchone()
            if row is None:
                return "not_found"
            if row["revoked_at"] is not None:
                return "already_revoked"
            connection.execute(
                "UPDATE keys SET revoked_at = ? WHERE key_hash = ?",
                (_to_iso(_utc_now()), key_hash),
            )
        return "revoked"

    def list_keys(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT key_prefix, created_at, expires_at, revoked_at FROM keys ORDER BY id DESC"
            ).fetchall()
        now = _utc_now()
        result: list[dict[str, Any]] = []
        for row in rows:
            status = "revoked" if row["revoked_at"] else (
                "expired" if _from_iso(row["expires_at"]) <= now else "active"
            )
            result.append({
                "key_prefix": row["key_prefix"],
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
                "status": status,
            })
        return result

    def stats(self) -> dict[str, int]:
        counts = {"total": 0, "active": 0, "expired": 0, "revoked": 0}
        for item in self.list_keys():
            counts["total"] += 1
            counts[item["status"]] += 1
        return counts

    def backup(self, destination: str | Path | None = None) -> Path:
        if destination is None:
            stamp = _utc_now().strftime("%Y%m%d-%H%M%S-%f")
            destination = self.db_path.parent / f"manager-backup-{stamp}.sqlite3"
        target = Path(destination).expanduser()
        if target.resolve() == self.db_path.resolve():
            raise ValueError("El respaldo no puede sobrescribir la base de datos activa.")
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        source = self._connect()
        backup = sqlite3.connect(target)
        try:
            source.backup(backup)
        finally:
            backup.close()
            source.close()
        try:
            target.chmod(0o600)
        except OSError:
            pass
        return target
