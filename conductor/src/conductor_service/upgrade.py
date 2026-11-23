"""Unattended upgrade behavior (design doc §9): what a startup does when the
database schema moves forward, and the automatic checks that decide whether
the new version may keep running.

Startup order for an upgrade (the recorded schema version sits below the
program's supported one):

    1. ``db.init_schema`` backs the database file up to ``<db>.pre-upgrade``;
    2. the migration statements run inside one transaction — a failure stops
       the startup and leaves the database untouched (no service starts);
    3. ``verify_upgraded_service`` runs against the live service; a failure
       stops the process, ``restore_database_backup`` puts the pre-upgrade
       file back, and the previous program version can run again.

The checks never use credentials: they look at the stored shapes the login
and handshake paths read, the references that tie services to accounts and
devices, and the documented unauthenticated answers of the live request
paths. On success the backup file stays in place as the rollback point for
a downgrade.

Usage examples:
    info = UpgradeInfo(previous_version=1, backup_path=path)
    if info.requires_verification:
        await verify_upgraded_service(db_path, db, base_url)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import aiohttp

from conductor_service import db as db_mod
from conductor_service.db import Database, read_schema_version

# Storage shapes of design doc §5 that the login and handshake paths rely on.
SCRYPT_SALT_BYTES = 16
SHA256_DIGEST_BYTES = 32


@dataclass(frozen=True)
class UpgradeInfo:
    """What this startup did to the database schema (set by the persistence context)."""

    previous_version: int | None
    backup_path: Path | None

    @property
    def requires_verification(self) -> bool:
        """True when this startup moved the schema forward (an upgrade happened)."""
        return self.backup_path is not None


class UpgradeVerificationError(RuntimeError):
    """The post-upgrade verification failed; the process must stop and restore the backup.

    ``failures`` lists every failed check, so one upgrade attempt reports all
    of its problems instead of only the first.
    """

    def __init__(self, failures: list[str]) -> None:
        self.failures = failures
        super().__init__("upgrade verification failed: " + "; ".join(failures))


async def verify_upgraded_service(db_path: Path, db: Database, base_url: str) -> None:
    """Run the automatic post-upgrade checks (design doc §9); raises UpgradeVerificationError.

    ``base_url`` is the loopback address this process answers on (the bound
    host and port, not the public origin). Every check collects a failure
    message; all of them run before the error is raised.
    """
    failures: list[str] = []
    version = await read_schema_version(db_path)
    if version != db_mod.SCHEMA_VERSION:
        failures.append(
            f"the database schema version is {version},"
            f" this program supports {db_mod.SCHEMA_VERSION}"
        )
    failures.extend(await _data_integrity_failures(db))
    failures.extend(await _live_surface_failures(db, base_url))
    if failures:
        raise UpgradeVerificationError(failures)


async def _data_integrity_failures(db: Database) -> list[str]:
    """Stored-row checks for everything the account login and device handshakes read."""
    failures: list[str] = []
    conn = db.connection
    async with conn.execute(
        "SELECT s.id FROM services s"
        " LEFT JOIN users u ON s.user_id = u.id"
        " LEFT JOIN devices d ON s.device_id = d.id"
        " WHERE u.id IS NULL OR d.id IS NULL LIMIT 5"
    ) as cursor:
        for row in await cursor.fetchall():
            failures.append(f"service {row[0]} points to a missing account or device")
    async with conn.execute(
        "SELECT d.id FROM devices d"
        " LEFT JOIN users u ON d.user_id = u.id"
        " WHERE u.id IS NULL LIMIT 5"
    ) as cursor:
        for row in await cursor.fetchall():
            failures.append(f"device {row[0]} points to a missing account")
    async with conn.execute(
        "SELECT id FROM users WHERE LENGTH(password_salt) != ? OR LENGTH(password_hash) != ?"
        " LIMIT 5",
        (SCRYPT_SALT_BYTES, SHA256_DIGEST_BYTES),
    ) as cursor:
        for row in await cursor.fetchall():
            failures.append(f"account {row[0]} stores a password digest of the wrong size")
    async with conn.execute(
        "SELECT id FROM devices WHERE LENGTH(token_hash) != ? LIMIT 5",
        (SHA256_DIGEST_BYTES,),
    ) as cursor:
        for row in await cursor.fetchall():
            failures.append(f"device {row[0]} stores a token digest of the wrong size")
    async with conn.execute(
        "SELECT id_hash FROM web_sessions WHERE LENGTH(id_hash) != ? LIMIT 5",
        (SHA256_DIGEST_BYTES,),
    ) as cursor:
        for _row in await cursor.fetchall():
            failures.append("a browser session stores a digest of the wrong size")
    async with conn.execute(
        "SELECT token_hash FROM app_tokens WHERE LENGTH(token_hash) != ? LIMIT 5",
        (SHA256_DIGEST_BYTES,),
    ) as cursor:
        for _row in await cursor.fetchall():
            failures.append("an app token stores a digest of the wrong size")
    return failures


async def _live_surface_failures(db: Database, base_url: str) -> list[str]:
    """Live requests against this process: the documented unauthenticated answers.

    Only GET requests and one rejected handshake, so the checks carry no side
    effects on rate-limit counters (design doc §6 counts arriving requests on
    the state-changing endpoints, which the checks do not touch).
    """
    failures: list[str] = []
    probe_service_id = await _probe_service_id(db)
    checks: list[tuple[str, int]] = [
        ("/", 200),
        ("/api/conductor/me", 401),
        ("/api/conductor/services", 401),
        (f"/p/{probe_service_id}/web/", 401),
    ]
    async with aiohttp.ClientSession() as http:
        for path, expected in checks:
            async with http.get(base_url + path) as response:
                if response.status != expected:
                    failures.append(f"GET {path} answered {response.status} (expected {expected})")
        try:
            ws = await http.ws_connect(
                base_url + "/connect/v1",
                headers={"Authorization": "Bearer upgrade-verification-invalid-token"},
            )
        except aiohttp.WSServerHandshakeError as exc:
            if exc.status != 401:
                failures.append(
                    "the /connect/v1 handshake answered"
                    f" {exc.status} for an invalid device token (expected 401)"
                )
        else:
            failures.append("the /connect/v1 handshake accepted an invalid device token")
            await ws.close()
    return failures


async def _probe_service_id(db: Database) -> str:
    """A service id to probe the proxied path with (a stored one; a made-up UUID otherwise).

    The proxied path answers 401 before ownership either way (design doc §4);
    a stored id makes the check walk the same lookup the live site would.
    """
    async with db.connection.execute("SELECT id FROM services LIMIT 1") as cursor:
        row = await cursor.fetchone()
    return row[0] if row is not None else "00000000-0000-0000-0000-000000000000"
