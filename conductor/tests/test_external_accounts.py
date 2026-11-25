"""External identity account tests for the schema version 2 transaction."""

from __future__ import annotations

import asyncio
import sqlite3

import pytest

from conductor_service.db import Database
from conductor_service.security import (
    hash_password,
    new_external_account_password,
    verify_password,
)
from conductor_service.store import Store

CREATED_AT = "2026-01-01T00:00:00.000Z"
ISSUER = "https://issuer.example"


async def _open_store(service_config) -> tuple[Database, Store]:
    db = Database(service_config.db_path)
    await db.connect()
    await db.init_schema()
    return db, Store(db)


def _credentials() -> tuple[str, bytes, bytes]:
    password = new_external_account_password()
    salt, digest = hash_password(password)
    return password, salt, digest


@pytest.mark.asyncio
async def test_external_account_uses_random_scrypt_credentials(service_config) -> None:
    """An external-only account stores a digest of a random 32-byte password."""
    password, salt, digest = _credentials()
    assert len(password) == 43
    assert "=" not in password
    assert password != new_external_account_password()

    db, store = await _open_store(service_config)
    try:
        result = await store.find_or_create_external_user(
            issuer=ISSUER,
            subject="subject-1",
            email="external@example.com",
            user_id="user-1",
            password_salt=salt,
            password_hash=digest,
            created_at=CREATED_AT,
        )
        assert result.status == "created"
        user = await store.get_user_by_email("external@example.com")
        assert user is not None
        assert verify_password(password, user["password_salt"], user["password_hash"])
        assert password.encode("utf-8") not in user["password_salt"] + user["password_hash"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_existing_external_identity_keeps_its_local_account(service_config) -> None:
    """A repeated identity returns the first account without changing its email."""
    _, salt, digest = _credentials()
    db, store = await _open_store(service_config)
    try:
        created = await store.find_or_create_external_user(
            issuer=ISSUER,
            subject="same-subject",
            email="first@example.com",
            user_id="user-1",
            password_salt=salt,
            password_hash=digest,
            created_at=CREATED_AT,
        )
        repeated = await store.find_or_create_external_user(
            issuer=ISSUER,
            subject="same-subject",
            email="changed@example.com",
            user_id="user-2",
            password_salt=salt,
            password_hash=digest,
            created_at=CREATED_AT,
        )
        assert created.status == "created"
        assert repeated.status == "existing"
        assert repeated.user_id == "user-1"
        assert repeated.email == "first@example.com"
        assert await store.get_user_by_email("changed@example.com") is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_existing_email_is_not_linked_to_new_external_identity(service_config) -> None:
    """A verified external email never links an existing password account automatically."""
    _, salt, digest = _credentials()
    db, store = await _open_store(service_config)
    try:
        assert await store.create_user("local-user", "shared@example.com", salt, digest, CREATED_AT)
        result = await store.find_or_create_external_user(
            issuer=ISSUER,
            subject="new-subject",
            email="shared@example.com",
            user_id="external-user",
            password_salt=salt,
            password_hash=digest,
            created_at=CREATED_AT,
        )
        assert result.status == "account_exists"
        assert result.user_id is None
        assert await store.get_user_by_external_identity(ISSUER, "new-subject") is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_concurrent_same_identity_returns_one_account(service_config) -> None:
    """Two first logins for one subject create one user and return its id to both."""
    _, salt, digest = _credentials()
    db, store = await _open_store(service_config)
    try:
        results = await asyncio.gather(
            store.find_or_create_external_user(
                issuer=ISSUER,
                subject="concurrent-subject",
                email="same@example.com",
                user_id="user-a",
                password_salt=salt,
                password_hash=digest,
                created_at=CREATED_AT,
            ),
            store.find_or_create_external_user(
                issuer=ISSUER,
                subject="concurrent-subject",
                email="same@example.com",
                user_id="user-b",
                password_salt=salt,
                password_hash=digest,
                created_at=CREATED_AT,
            ),
        )
        assert {result.status for result in results} == {"created", "existing"}
        assert len({result.user_id for result in results}) == 1
        async with db.connection.execute("SELECT COUNT(*) FROM users") as cursor:
            assert (await cursor.fetchone())[0] == 1
        async with db.connection.execute("SELECT COUNT(*) FROM external_identities") as cursor:
            assert (await cursor.fetchone())[0] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_concurrent_identities_with_same_email_create_one_account(service_config) -> None:
    """Different subjects racing for one email produce one account and one conflict."""
    _, salt, digest = _credentials()
    db, store = await _open_store(service_config)
    try:
        results = await asyncio.gather(
            *(
                store.find_or_create_external_user(
                    issuer=ISSUER,
                    subject=f"subject-{suffix}",
                    email="one@example.com",
                    user_id=f"user-{suffix}",
                    password_salt=salt,
                    password_hash=digest,
                    created_at=CREATED_AT,
                )
                for suffix in ("a", "b")
            )
        )
        assert {result.status for result in results} == {"created", "account_exists"}
        async with db.connection.execute("SELECT COUNT(*) FROM users") as cursor:
            assert (await cursor.fetchone())[0] == 1
        async with db.connection.execute("SELECT COUNT(*) FROM external_identities") as cursor:
            assert (await cursor.fetchone())[0] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_external_accounts_and_web_sessions_share_transaction_lock(service_config) -> None:
    """Concurrent external accounts and password sessions serialize on one connection."""
    _, salt, digest = _credentials()
    db, store = await _open_store(service_config)
    try:
        assert await store.create_user(
            "password-user", "password@example.com", salt, digest, CREATED_AT
        )
        operations = []
        for index in range(10):
            operations.extend(
                (
                    store.find_or_create_external_user(
                        issuer=ISSUER,
                        subject=f"mixed-subject-{index}",
                        email=f"mixed-{index}@example.com",
                        user_id=f"mixed-user-{index}",
                        password_salt=salt,
                        password_hash=digest,
                        created_at=CREATED_AT,
                    ),
                    store.create_web_session(
                        user_id="password-user",
                        token_hash=index.to_bytes(32),
                        created_at=CREATED_AT,
                        expires_at="2026-01-08T00:00:00.000Z",
                    ),
                )
            )

        results = await asyncio.gather(*operations)

        assert all(result.status == "created" for result in results[::2])
        async with db.connection.execute("SELECT COUNT(*) FROM web_sessions") as cursor:
            assert (await cursor.fetchone())[0] == 10
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_identity_insert_failure_rolls_back_new_user(service_config) -> None:
    """The user insert is removed when the matching identity insert fails."""
    _, salt, digest = _credentials()
    db, store = await _open_store(service_config)
    try:
        await db.connection.execute(
            "CREATE TRIGGER reject_external_identity BEFORE INSERT ON external_identities "
            "BEGIN SELECT RAISE(ABORT, 'rejected for test'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="rejected for test"):
            await store.find_or_create_external_user(
                issuer=ISSUER,
                subject="subject",
                email="rollback@example.com",
                user_id="rollback-user",
                password_salt=salt,
                password_hash=digest,
                created_at=CREATED_AT,
            )
        assert await store.get_user_by_email("rollback@example.com") is None
    finally:
        await db.close()
