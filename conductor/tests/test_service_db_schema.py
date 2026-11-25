"""Database schema tests (design doc §5, §9): table shapes, indexes, FK enforcement,
migration framework guards, and the digest-only storage of credentials.
"""

from __future__ import annotations

import aiosqlite
import pytest

from conductor_service.db import (
    SCHEMA_VERSION,
    Database,
    SchemaTooNewError,
    pre_upgrade_backup_path,
    read_schema_version,
)
from conductor_service.keys import KEY_CONFIG
from conductor_service.security import sha256_digest
from helpers import PASSWORD, register_user

EXPECTED_COLUMNS: dict[str, set[str]] = {
    "users": {"id", "email", "password_salt", "password_hash", "created_at"},
    "external_identities": {"issuer", "subject", "user_id", "created_at"},
    "external_login_requests": {
        "state_hash",
        "browser_hash",
        "provider",
        "issuer",
        "client_id",
        "verifier",
        "nonce",
        "next_path",
        "expires_at",
    },
    "web_sessions": {"id_hash", "user_id", "created_at", "expires_at"},
    "app_tokens": {"token_hash", "user_id", "created_at", "expires_at"},
    "device_codes": {
        "code_hash",
        "user_code_hash",
        "device_name",
        "status",
        "user_id",
        "created_at",
        "expires_at",
    },
    "devices": {"id", "user_id", "token_hash", "name", "created_at"},
    "services": {"id", "device_id", "user_id", "name", "created_at", "last_seen_at"},
    "rate_limits": {"scope", "subject_hash", "window_started_at", "attempts"},
}

EXPECTED_INDEXES = {
    "idx_web_sessions_user",
    "idx_app_tokens_user",
    "idx_devices_user",
    "idx_services_user",
    "idx_external_identities_user",
    "idx_external_login_requests_expires",
}


@pytest.mark.asyncio
async def test_fresh_database_has_design_doc_shape(service_config) -> None:
    """A fresh database carries every §5 table with exactly the declared columns and indexes."""
    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        async with aiosqlite.connect(db_path) as conn:
            for table, expected in EXPECTED_COLUMNS.items():
                async with conn.execute(f"PRAGMA table_info({table})") as cursor:
                    columns = {row[1] for row in await cursor.fetchall()}
                assert columns == expected, table
            async with conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name IS NOT NULL"
            ) as cursor:
                names = {row[0] for row in await cursor.fetchall()}
        assert names >= EXPECTED_INDEXES
        assert await read_schema_version(db_path) == SCHEMA_VERSION == 2
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_version_one_database_migrates_to_external_auth_schema(service_config) -> None:
    """The version 2 migration preserves local accounts and adds both external tables."""
    db_path = service_config.db_path
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        await conn.execute(
            "CREATE TABLE users ("
            "id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_salt BLOB NOT NULL, "
            "password_hash BLOB NOT NULL, created_at TEXT NOT NULL)"
        )
        await conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '1')")
        await conn.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'existing@example.com', x'00', x'01',"
            " '2026-01-01T00:00:00.000Z')"
        )
        await conn.commit()

    db = Database(db_path)
    await db.connect()
    try:
        assert await db.init_schema() == 1
        assert await read_schema_version(db_path) == 2
        async with db.connection.execute("SELECT email FROM users WHERE id = 'u1'") as cursor:
            assert (await cursor.fetchone())[0] == "existing@example.com"
        for table in ("external_identities", "external_login_requests"):
            async with db.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ) as cursor:
                assert await cursor.fetchone() is not None
    finally:
        await db.close()

    backup = pre_upgrade_backup_path(db_path)
    assert backup.is_file()
    assert await read_schema_version(backup) == 1


@pytest.mark.asyncio
async def test_external_login_request_constraints(service_config) -> None:
    """Login requests accept only documented providers and credential lengths."""
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        values = (
            bytes(32),
            bytes(32),
            "google",
            "https://accounts.google.com",
            "client",
            "v" * 43,
            "n" * 43,
            "/services",
            "2026-01-01T00:10:00.000Z",
        )
        await db.connection.execute(
            "INSERT INTO external_login_requests("
            "state_hash, browser_hash, provider, issuer, client_id, verifier, nonce,"
            " next_path, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        for invalid_values in (
            (*values[:2], "unknown", *values[3:]),
            (bytes(31), *values[1:]),
            (values[0], bytes(31), *values[2:]),
            (*values[:5], "short", *values[6:]),
        ):
            await db.connection.execute("DELETE FROM external_login_requests")
            with pytest.raises(aiosqlite.IntegrityError):
                await db.connection.execute(
                    "INSERT INTO external_login_requests("
                    "state_hash, browser_hash, provider, issuer, client_id, verifier, nonce,"
                    " next_path, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    invalid_values,
                )
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_external_auth_nullability_matches_the_design(service_config) -> None:
    """Only the external login nonce may be NULL."""
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        async with db.connection.execute("PRAGMA table_info(external_identities)") as cursor:
            identity_columns = {row[1]: bool(row[3]) for row in await cursor.fetchall()}
        async with db.connection.execute("PRAGMA table_info(external_login_requests)") as cursor:
            request_columns = {row[1]: bool(row[3]) for row in await cursor.fetchall()}
        assert all(identity_columns.values())
        assert request_columns.pop("nonce") is False
        assert all(request_columns.values())
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_services_index_covers_user_name_id(service_config) -> None:
    """The services index is the (user_id, name, id) composite of design doc §5."""
    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("PRAGMA index_info(idx_services_user)") as cursor,
        ):
            columns = [row[2] for row in await cursor.fetchall()]
        assert columns == ["user_id", "name", "id"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_foreign_keys_are_enforced(service_config) -> None:
    """A session row for a missing user violates the declared foreign key."""
    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        conn = db.connection
        with pytest.raises(aiosqlite.IntegrityError):
            await conn.execute(
                "INSERT INTO web_sessions(id_hash, user_id, created_at, expires_at)"
                " VALUES (x'00', 'no-such-user', '2026-01-01T00:00:00.000Z',"
                " '2000-01-01T00:00:00.000Z')"
            )
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_deleting_user_cascades_sessions(service_config) -> None:
    """Removing an account removes its sessions and tokens in the same statement."""
    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        conn = db.connection
        await conn.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'user@example.com', x'00', x'00', '2026-01-01T00:00:00.000Z')"
        )
        await conn.execute(
            "INSERT INTO web_sessions(id_hash, user_id, created_at, expires_at)"
            " VALUES (x'01', 'u1', '2026-01-01T00:00:00.000Z', '2027-01-01T00:00:00.000Z')"
        )
        await conn.execute(
            "INSERT INTO external_identities(issuer, subject, user_id, created_at)"
            " VALUES ('https://issuer.example', 'subject', 'u1', '2026-01-01T00:00:00.000Z')"
        )
        await conn.execute("DELETE FROM users WHERE id = 'u1'")
        async with conn.execute("SELECT COUNT(*) FROM web_sessions") as cursor:
            count = (await cursor.fetchone())[0]
        assert count == 0
        async with conn.execute("SELECT COUNT(*) FROM external_identities") as cursor:
            identity_count = (await cursor.fetchone())[0]
        assert identity_count == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_failed_migration_rolls_back_completely(service_config, monkeypatch) -> None:
    """A migration statement failing mid-way leaves the database at its old version (design doc §9).

    The whole startup schema step — migration statements, schema top-up and
    the version write — runs inside one transaction, so nothing of the
    interrupted step survives: no probe table, no moved version marker.
    """
    import sqlite3

    import conductor_service.db as db_module

    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()  # fresh v2 database
        monkeypatch.setattr(db_module, "SCHEMA_VERSION", 3)
        monkeypatch.setattr(
            db_module,
            "_MIGRATIONS",
            {
                3: (
                    "CREATE TABLE migration_probe (id TEXT PRIMARY KEY)",
                    "THIS IS NOT VALID SQL",
                )
            },
        )
        with pytest.raises(sqlite3.OperationalError):
            await db.init_schema()
        assert await read_schema_version(db_path) == 2
        async with (
            aiosqlite.connect(db_path) as conn,
            conn.execute("SELECT name FROM sqlite_master WHERE name = 'migration_probe'") as cursor,
        ):
            assert await cursor.fetchone() is None
        # The database stays usable: with the real (empty) migration set the
        # same call succeeds and leaves the version untouched.
        monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
        monkeypatch.setattr(db_module, "_MIGRATIONS", {})
        await db.init_schema()
        assert await read_schema_version(db_path) == 2
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_init_schema_is_repeatable(service_config) -> None:
    """Running init_schema twice keeps the database at the same version."""
    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        await db.init_schema()
        assert await read_schema_version(db_path) == SCHEMA_VERSION
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_newer_database_refuses_to_start(service_config) -> None:
    """A database written by a newer program stops the old one (design doc §9)."""
    db_path = service_config.db_path
    db = Database(db_path)
    await db.connect()
    try:
        await db.init_schema()
        await db.connection.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', '99')"
            " ON CONFLICT(key) DO UPDATE SET value = '99'"
        )
        await db.connection.commit()
        with pytest.raises(SchemaTooNewError):
            await db.init_schema()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_credentials_are_stored_as_digests_only(client) -> None:
    """The database never holds the raw password or the raw session token (design doc §5)."""
    status, _, cookie = await register_user(client, email="digest@example.com")
    assert status == 201 and cookie
    async with aiosqlite.connect(client.app[KEY_CONFIG].db_path) as conn:
        async with conn.execute(
            "SELECT password_salt, password_hash FROM users WHERE email = 'digest@example.com'"
        ) as cursor:
            salt, digest = await cursor.fetchone()
        async with conn.execute("SELECT id_hash FROM web_sessions") as cursor:
            (id_hash,) = await cursor.fetchone()
    assert len(salt) == 16
    assert len(digest) == 32
    assert PASSWORD.encode("utf-8") not in salt + digest
    assert id_hash == sha256_digest(cookie)
    assert cookie.encode("utf-8") != id_hash
