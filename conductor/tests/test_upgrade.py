"""Unattended upgrade tests (design doc §9): the pre-upgrade backup, the
restore after a failed verification, the automatic post-upgrade checks, and
the guarantee that an upgrade keeps browser sessions, app tokens, device
tokens and service ids working unchanged.

The current schema is version 1, so the upgrade tests patch a synthetic
version 2 into the database module (one harmless extra table) — the same
technique the rollback test in test_db_schema.py uses. The podium side of
the upgrade story (reconnect from persisted authorization) is covered by
the podium connector tests; the conductor side proves here that the same
device token re-admits with the same service id after the upgrade.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import aiosqlite
import pytest
from aiohttp.test_utils import TestClient, TestServer

import conductor_service.db as db_module
from conductor_service.config import Config
from conductor_service.db import (
    Database,
    pre_upgrade_backup_path,
    read_schema_version,
    restore_database_backup,
)
from conductor_service.keys import KEY_CONFIG, KEY_DB
from conductor_service.server import create_app, serve
from conductor_service.upgrade import (
    UpgradeInfo,
    UpgradeVerificationError,
    verify_upgraded_service,
)
from conftest import (
    PASSWORD,
    PUBLIC_URL,
    bearer_headers,
    cookie_headers,
    register_user,
    run_device_authorization,
)
from proxy_fakes import FakeTunnelClient

# The synthetic next version the upgrade tests move to: one extra table.
V2_MIGRATIONS = {2: ("CREATE TABLE upgrade_probe (id TEXT PRIMARY KEY)",)}


@pytest.mark.asyncio
async def test_upgrade_backs_up_before_migrating(service_config, monkeypatch) -> None:
    """An upgrade run copies the file first; the copy holds the old version and data."""
    db = Database(service_config.db_path)
    await db.connect()
    try:
        assert await db.init_schema() is None  # fresh file: created, no previous version
        await db.connection.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'backup@example.com', x'00', x'01', '2026-01-01T00:00:00.000Z')"
        )
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    db = Database(service_config.db_path)
    await db.connect()
    try:
        assert await db.init_schema() == 1  # this startup upgraded from version 1
        assert await read_schema_version(service_config.db_path) == 2
    finally:
        await db.close()

    backup = pre_upgrade_backup_path(service_config.db_path)
    assert backup.is_file()
    assert await read_schema_version(backup) == 1
    async with aiosqlite.connect(backup) as conn:
        async with conn.execute("SELECT email FROM users") as cursor:
            assert (await cursor.fetchone())[0] == "backup@example.com"
        with pytest.raises(sqlite3.OperationalError):
            await conn.execute("SELECT COUNT(*) FROM upgrade_probe")
    # The live file did get the migration's table.
    async with aiosqlite.connect(service_config.db_path) as conn:
        await conn.execute("SELECT COUNT(*) FROM upgrade_probe")


@pytest.mark.asyncio
async def test_no_backup_without_an_upgrade(service_config) -> None:
    """Fresh creation and same-version restarts never write a backup."""
    db = Database(service_config.db_path)
    await db.connect()
    try:
        assert await db.init_schema() is None
        assert not pre_upgrade_backup_path(service_config.db_path).exists()
        assert await db.init_schema() == 1
        assert not pre_upgrade_backup_path(service_config.db_path).exists()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_interrupted_upgrade_keeps_the_old_version_and_retries(
    service_config, monkeypatch
) -> None:
    """A process interruption mid-migration rolls back; the next startup migrates (design doc §9).

    The interruption is deterministic: a wrapper around the real connection
    raises CancelledError exactly on the migration's own statement, standing
    in for the process dying at that point.
    """

    class InterruptedConnection:
        """Delegates everything to the real connection, interrupts one statement."""

        def __init__(self, real: aiosqlite.Connection) -> None:
            self._real = real

        def execute(self, sql: str, *args: Any) -> Any:
            # Raise before returning the statement's context manager, so the
            # interruption lands exactly where the process would have died.
            if sql.lstrip().upper().startswith("CREATE TABLE UPGRADE_PROBE"):
                raise asyncio.CancelledError()
            return self._real.execute(sql, *args)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._real, name)

    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        await db.connection.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'interrupt@example.com', x'00', x'01', '2026-01-01T00:00:00.000Z')"
        )
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    db = Database(service_config.db_path)
    await db.connect()
    real_conn = db._conn
    db._conn = InterruptedConnection(real_conn)
    try:
        with pytest.raises(asyncio.CancelledError):
            await db.init_schema()
    finally:
        db._conn = real_conn
        await db.close()

    # The interrupted upgrade left the database at its old version, data
    # intact, with the pre-upgrade backup already written.
    assert await read_schema_version(service_config.db_path) == 1
    async with aiosqlite.connect(service_config.db_path) as conn:
        async with conn.execute("SELECT COUNT(*) FROM users") as cursor:
            assert (await cursor.fetchone())[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            await conn.execute("SELECT COUNT(*) FROM upgrade_probe")
    backup = pre_upgrade_backup_path(service_config.db_path)
    assert backup.is_file()
    assert await read_schema_version(backup) == 1

    # The next startup completes the same upgrade.
    db = Database(service_config.db_path)
    await db.connect()
    try:
        assert await db.init_schema() == 1
        assert await read_schema_version(service_config.db_path) == 2
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_upgrade_preserves_sessions_tokens_and_service_identity(
    service_config, monkeypatch
) -> None:
    """After an upgrade: the old browser session, app token and device token all still work.

    The device token completing the handshake with the unchanged service id
    is the connection rebuild of design doc §9: podium reconnects from its
    persisted authorization and no one has to sign in again.
    """
    async with TestClient(TestServer(create_app(service_config))) as client:
        status, body, cookie = await register_user(client, email="keep@example.com")
        assert status == 201 and cookie
        user_id = body["user"]["id"]
        response = await client.post(
            "/api/conductor/app-tokens", json={"email": "keep@example.com", "password": PASSWORD}
        )
        assert response.status == 201
        app_token = (await response.json())["token"]
        payload = await run_device_authorization(client, cookie, "Study MacBook")
        device_token = payload["device_token"]
        service_id = payload["service_id"]

    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    async with TestClient(TestServer(create_app(service_config))) as client:
        # The upgrade happened: the file moved to version 2, the backup holds version 1.
        assert await read_schema_version(service_config.db_path) == 2
        backup = pre_upgrade_backup_path(service_config.db_path)
        assert backup.is_file() and await read_schema_version(backup) == 1

        # The old browser session still names the same account.
        response = await client.get("/api/conductor/me", headers=cookie_headers(cookie))
        assert response.status == 200
        assert (await response.json())["user"]["id"] == user_id

        # The old app token still lists the same service.
        response = await client.get("/api/conductor/services", headers=bearer_headers(app_token))
        assert response.status == 200
        assert [item["id"] for item in (await response.json())["items"]] == [service_id]

        # The old device token reconnects and gets the same service id back.
        tunnel = FakeTunnelClient(client, device_token)
        assert await tunnel.connect() == service_id
        response = await client.get("/api/conductor/services", headers=bearer_headers(app_token))
        assert (await response.json())["items"][0]["online"] is True
        await tunnel.close()


@pytest.mark.asyncio
async def test_verification_passes_on_a_healthy_service(client: TestClient) -> None:
    """Every automatic check passes, the accounted journey included, on a real service.

    The accounted checks walk a short-lived account through register, sign
    in, device authorization, a valid tunnel handshake, one proxied HTTP
    request and one proxied WebSocket exchange (design doc §9), and remove
    everything they created afterwards.
    """
    status, _body, cookie = await register_user(client)
    assert status == 201 and cookie
    await run_device_authorization(client, cookie, "Study MacBook")
    db_path = client.app[KEY_CONFIG].db_path
    base_url = str(client.make_url("/")).rstrip("/")
    await verify_upgraded_service(db_path, client.app[KEY_DB], base_url, PUBLIC_URL)
    # Only the fixture account's rows are left: the checks cleaned up after
    # themselves.
    async with (
        aiosqlite.connect(db_path) as conn,
        conn.execute("SELECT COUNT(*) FROM users") as users_cursor,
        conn.execute("SELECT COUNT(*) FROM services") as services_cursor,
    ):
        assert (await users_cursor.fetchone())[0] == 1
        assert (await services_cursor.fetchone())[0] == 1


@pytest.mark.asyncio
async def test_verification_collects_every_failure(client: TestClient) -> None:
    """Broken references and wrong-size digests are all reported in one run.

    The rows are inserted through a raw connection with foreign keys off —
    the corruption the checks exist to catch is what a bad migration could
    leave behind. The live checks still pass against the running app.
    """
    db_path = client.app[KEY_CONFIG].db_path
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("PRAGMA foreign_keys = OFF")
        await conn.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u-bad', 'bad@example.com', x'00', x'00', '2026-01-01T00:00:00.000Z')"
        )
        await conn.execute(
            "INSERT INTO devices(id, user_id, token_hash, name, created_at)"
            " VALUES ('d-bad', 'missing-user', x'00', 'broken', '2026-01-01T00:00:00.000Z')"
        )
        await conn.execute(
            "INSERT INTO services(id, device_id, user_id, name, created_at, last_seen_at)"
            " VALUES ('s-bad', 'missing-device', 'missing-user', 'broken',"
            " '2026-01-01T00:00:00.000Z', NULL)"
        )
        await conn.execute(
            "INSERT INTO web_sessions(id_hash, user_id, created_at, expires_at)"
            " VALUES (x'00', 'u-bad', '2026-01-01T00:00:00.000Z', '2027-01-01T00:00:00.000Z')"
        )
        await conn.execute(
            "INSERT INTO app_tokens(token_hash, user_id, created_at, expires_at)"
            " VALUES (x'00', 'u-bad', '2026-01-01T00:00:00.000Z', '2027-01-01T00:00:00.000Z')"
        )
        # A service whose account exists but differs from its device's
        # account: the reference checks alone would pass this.
        await conn.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u2', 'second@example.com', ?, ?, '2026-01-01T00:00:00.000Z')",
            (bytes(16), bytes(32)),
        )
        await conn.execute(
            "INSERT INTO devices(id, user_id, token_hash, name, created_at)"
            " VALUES ('d2', 'u2', ?, 'misowned', '2026-01-01T00:00:00.000Z')",
            (bytes(32),),
        )
        await conn.execute(
            "INSERT INTO services(id, device_id, user_id, name, created_at, last_seen_at)"
            " VALUES ('s2', 'd2', 'u-bad', 'misowned', '2026-01-01T00:00:00.000Z', NULL)"
        )
        await conn.commit()

    db = Database(db_path)
    await db.connect()
    try:
        with pytest.raises(UpgradeVerificationError) as info:
            base_url = str(client.make_url("/")).rstrip("/")
            await verify_upgraded_service(db_path, db, base_url, PUBLIC_URL)
    finally:
        await db.close()
    messages = "; ".join(info.value.failures)
    assert "service s-bad points to a missing account or device" in messages
    assert "device d-bad points to a missing account" in messages
    assert "account u-bad stores a password digest of the wrong size" in messages
    assert "device d-bad stores a token digest of the wrong size" in messages
    assert "a browser session stores a digest of the wrong size" in messages
    assert "an app token stores a digest of the wrong size" in messages
    assert "service s2 belongs to a different account than its device" in messages


@pytest.mark.asyncio
async def test_verification_reports_a_failed_accounted_step(client: TestClient) -> None:
    """A failing step of the accounted journey fails the verification with a clear message.

    The per-IP registration window (design doc §6: 5 per hour) is exhausted
    first, so the checks' own account registration answers 429 like any
    other client's would.
    """
    for number in range(5):
        status, _body, _cookie = await register_user(client, email=f"filler-{number}@example.com")
        assert status == 201
    db_path = client.app[KEY_CONFIG].db_path
    base_url = str(client.make_url("/")).rstrip("/")
    with pytest.raises(UpgradeVerificationError) as info:
        await verify_upgraded_service(db_path, client.app[KEY_DB], base_url, PUBLIC_URL)
    messages = "; ".join(info.value.failures)
    assert "registering the verification account answered 429" in messages


@pytest.mark.asyncio
async def test_serve_completes_an_upgrade_and_stays_up(service_config, monkeypatch) -> None:
    """The served process migrates, passes the checks, and keeps running."""
    async with TestClient(TestServer(create_app(service_config))) as client:
        _status, body, _cookie = await register_user(client, email="upgrade@example.com")
        user_id = body["user"]["id"]
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    ready = asyncio.Event()
    task = asyncio.create_task(serve(service_config, ready=ready))
    try:
        await asyncio.wait_for(ready.wait(), 10)
        assert await read_schema_version(service_config.db_path) == 2
        backup = pre_upgrade_backup_path(service_config.db_path)
        assert backup.is_file() and await read_schema_version(backup) == 1
        async with (
            aiosqlite.connect(service_config.db_path) as conn,
            conn.execute("SELECT id FROM users") as cursor,
        ):
            assert [row[0] for row in await cursor.fetchall()] == [user_id]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_serve_verification_failure_restores_the_backup(service_config, monkeypatch) -> None:
    """Failed post-upgrade checks stop the process and put the old file back (design doc §9)."""
    async with TestClient(TestServer(create_app(service_config))) as client:
        await register_user(client, email="restore@example.com")
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    async def failing_verification(
        db_path: Path, db: Database, base_url: str, public_url: str
    ) -> None:
        raise UpgradeVerificationError(["the checks are broken"])

    monkeypatch.setattr("conductor_service.server.verify_upgraded_service", failing_verification)

    with pytest.raises(UpgradeVerificationError):
        await serve(service_config)

    # The database is back at the pre-upgrade state: the previous program
    # version can open it, and the account data is intact.
    assert await read_schema_version(service_config.db_path) == 1
    async with aiosqlite.connect(service_config.db_path) as conn:
        async with conn.execute("SELECT email FROM users") as cursor:
            assert (await cursor.fetchone())[0] == "restore@example.com"
        with pytest.raises(sqlite3.OperationalError):
            await conn.execute("SELECT COUNT(*) FROM upgrade_probe")
    # The backup file stays in place as the rollback point, and the atomic
    # swap left no staging file behind.
    assert pre_upgrade_backup_path(service_config.db_path).is_file()
    assert not Path(str(service_config.db_path) + ".restore-staging").exists()


@pytest.mark.asyncio
async def test_serve_migration_failure_stops_without_serving(service_config, monkeypatch) -> None:
    """A failing migration stops the startup with the database unchanged (design doc §9)."""
    async with TestClient(TestServer(create_app(service_config))) as client:
        await register_user(client, email="failed@example.com")
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(
        db_module,
        "_MIGRATIONS",
        {2: ("CREATE TABLE migration_probe (id TEXT PRIMARY KEY)", "THIS IS NOT VALID SQL")},
    )

    with pytest.raises(sqlite3.OperationalError):
        await serve(service_config)

    assert await read_schema_version(service_config.db_path) == 1
    # The backup was written before the migration ran; the account data survived.
    backup = pre_upgrade_backup_path(service_config.db_path)
    assert backup.is_file() and await read_schema_version(backup) == 1
    async with (
        aiosqlite.connect(service_config.db_path) as conn,
        conn.execute("SELECT email FROM users") as cursor,
    ):
        assert (await cursor.fetchone())[0] == "failed@example.com"


@pytest.mark.asyncio
async def test_restore_first_merges_the_discarded_wal(service_config, monkeypatch) -> None:
    """The database being discarded is checkpointed before the swap (design doc §9).

    Its committed WAL content merges into the main file first: an interruption
    after that point cannot lose committed data, and a WAL surviving the swap
    carries no pages that could replay into the restored file.
    """
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        await db.connection.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'walmerge@example.com', x'00', x'01', '2026-01-01T00:00:00.000Z')"
        )
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()  # upgrade to version 2, so a restore has something to undo
    finally:
        await db.close()

    # A commit that exists only in the WAL of the database being discarded:
    # the writer connection stays open, so nothing has checkpointed it yet.
    writer = await aiosqlite.connect(service_config.db_path)
    try:
        await writer.execute("INSERT INTO upgrade_probe (id) VALUES ('held')")
        await writer.commit()
        wal = Path(str(service_config.db_path) + "-wal")
        assert wal.exists() and wal.stat().st_size > 0

        def failing_replace(source: object, target: object) -> None:
            raise OSError("simulated swap failure")

        monkeypatch.setattr(db_module.os, "replace", failing_replace)
        backup = pre_upgrade_backup_path(service_config.db_path)
        with pytest.raises(OSError, match="simulated swap failure"):
            restore_database_backup(service_config.db_path, backup)
        # The checkpoint ran before the swap attempt: the WAL now holds
        # nothing, so the committed row lives in the main file alone.
        assert wal.stat().st_size == 0
    finally:
        await writer.close()


@pytest.mark.asyncio
async def test_real_address_opens_only_after_verification_passes(
    service_config, monkeypatch
) -> None:
    """The configured address stays closed while the checks run (design doc §9).

    The verification window binds a loopback-only listener on an ephemeral
    port, so no outside write can land between the pre-upgrade backup and a
    possible restore; the real address opens only after the checks passed.
    """
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()  # a version 1 file, so this startup upgrades
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    # A fixed port outside the ephemeral range, so the loopback verification
    # listener (port 0) can never collide with it.
    real_port = 18420
    config = Config(
        host="127.0.0.1",
        port=real_port,
        home=service_config.home,
        public_url=service_config.public_url,
    )

    verification_calls: list[str] = []

    async def checking_verification(
        db_path: Path, db: Database, base_url: str, public_url: str
    ) -> None:
        verification_calls.append(base_url)
        # While the checks run, the configured address must refuse connections.
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", real_port), 1
            )
        except (TimeoutError, OSError):
            return
        writer.close()
        raise AssertionError("the configured address accepted connections before the checks passed")

    monkeypatch.setattr("conductor_service.server.verify_upgraded_service", checking_verification)

    ready = asyncio.Event()
    task = asyncio.create_task(serve(config, ready=ready))
    try:
        await asyncio.wait_for(ready.wait(), 15)
        assert len(verification_calls) == 1
        assert verification_calls[0].startswith("http://127.0.0.1:")
        assert not verification_calls[0].endswith(f":{real_port}")
        # After the checks passed, the configured address accepts connections.
        _reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", real_port), 5)
        writer.close()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_bind_failure_after_verification_restores_the_backup(
    service_config, monkeypatch
) -> None:
    """A real address that cannot open after the checks passed restores the backup.

    The upgraded startup must either serve or restore: a bind failure after
    the migration would otherwise leave the database at the new version,
    which the previous program version cannot read (design doc §9).
    """
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        # Correct digest sizes: the checks must pass so the failure lands on
        # the real address's bind, not on the stored-data checks.
        await db.connection.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'bindfail@example.com', ?, ?, '2026-01-01T00:00:00.000Z')",
            (bytes(16), bytes(32)),
        )
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)

    # Occupy the real address so the post-verification bind fails while the
    # checks themselves run to completion against the loopback listener.
    async def drop_connection(_reader: asyncio.StreamReader, _writer: asyncio.StreamWriter) -> None:
        return None

    blocker = await asyncio.start_server(drop_connection, "127.0.0.1", 0)
    real_port = blocker.sockets[0].getsockname()[1]
    config = Config(
        host="127.0.0.1",
        port=real_port,
        home=service_config.home,
        public_url=service_config.public_url,
    )
    try:
        with pytest.raises(UpgradeVerificationError) as info:
            await serve(config)
    finally:
        blocker.close()
        await blocker.wait_closed()
    assert "opening the service address failed" in "; ".join(info.value.failures)
    # The database is back at the pre-upgrade state with its data intact.
    assert await read_schema_version(service_config.db_path) == 1
    async with (
        aiosqlite.connect(service_config.db_path) as conn,
        conn.execute("SELECT email FROM users") as cursor,
    ):
        assert (await cursor.fetchone())[0] == "bindfail@example.com"


@pytest.mark.asyncio
async def test_unregistered_migration_version_stops_the_startup(
    service_config, monkeypatch
) -> None:
    """A claimed version without registered statements stops before anything is written.

    An unmigrated database can never be marked as upgraded: the registration
    check runs before the backup and the migration transaction, so a program
    bug that bumps the version without registering its statements cannot
    touch the file at all.
    """
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        await db.connection.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'unregistered@example.com', x'00', x'01', '2026-01-01T00:00:00.000Z')"
        )
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", {})  # version 2 claimed, never registered

    db = Database(service_config.db_path)
    await db.connect()
    try:
        with pytest.raises(RuntimeError, match="no registered migration"):
            await db.init_schema()
    finally:
        await db.close()
    # The old version and its data survive, and not even the backup file
    # was created.
    assert await read_schema_version(service_config.db_path) == 1
    assert not pre_upgrade_backup_path(service_config.db_path).exists()


@pytest.mark.asyncio
async def test_restore_copy_failure_leaves_the_live_files(service_config, monkeypatch) -> None:
    """An interrupted restore cannot half-write the database: the copy is staged and swapped."""
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()
        await db.connection.execute(
            "INSERT INTO users(id, email, password_salt, password_hash, created_at)"
            " VALUES ('u1', 'atomic@example.com', x'00', x'01', '2026-01-01T00:00:00.000Z')"
        )
    finally:
        await db.close()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(db_module, "_MIGRATIONS", V2_MIGRATIONS)
    db = Database(service_config.db_path)
    await db.connect()
    try:
        await db.init_schema()  # upgrade to version 2, so a restore has something to undo
    finally:
        await db.close()

    class FailingShutil:
        """A copy step that fails, standing in for a disk error mid-restore."""

        @staticmethod
        def copyfile(source: object, target: object) -> None:
            raise OSError("simulated copy failure")

    monkeypatch.setattr(db_module, "shutil", FailingShutil())
    backup = pre_upgrade_backup_path(service_config.db_path)
    with pytest.raises(OSError, match="simulated copy failure"):
        restore_database_backup(service_config.db_path, backup)
    # The live file is untouched and still readable at the migrated version.
    assert await read_schema_version(service_config.db_path) == 2
    assert not Path(str(service_config.db_path) + ".restore-staging").exists()


def test_restore_without_a_backup_file_raises(service_config) -> None:
    """A missing backup is reported before any live file is touched."""
    missing = service_config.home / "absent.bak"
    with pytest.raises(FileNotFoundError):
        restore_database_backup(service_config.db_path, missing)


def test_upgrade_info_requires_verification_only_for_a_real_upgrade() -> None:
    """Fresh creations and same-version startups skip the checks; upgrades run them."""
    assert not UpgradeInfo(previous_version=None, backup_path=None).requires_verification
    assert UpgradeInfo(previous_version=1, backup_path=Path("/tmp/backup")).requires_verification
