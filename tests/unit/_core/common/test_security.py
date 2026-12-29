"""Contract tests for the shared password helper (#322).

Two properties are pinned here because both are invisible to a functional test:

1. The bcrypt work must not run on the event loop. bcrypt is deliberately slow
   (~220 ms measured), so a synchronous call from ``async def`` stalls **every**
   concurrent task in the process, health checks included — it is not per-request
   latency.
2. Verification must cost the same whether or not the principal exists, so an
   unauthenticated caller cannot enumerate usernames by timing the response.
"""

from __future__ import annotations

import threading
import uuid

import bcrypt
import pytest

from src._core.common import security


class TestPasswordHelperIsAwaitable:
    """The async API is what callers must use; the sync one stays for tooling."""

    async def test_hash_and_verify_round_trip(self):
        raw = uuid.uuid4().hex
        digest = await security.hash_password_async(raw)
        assert await security.verify_password_async(raw, digest) is True
        assert await security.verify_password_async(uuid.uuid4().hex, digest) is False

    async def test_hash_does_not_block_the_event_loop(self, monkeypatch):
        """Hashing must run on a worker thread, not the event loop thread.

        Without offloading, bcrypt (~220 ms) stalls every concurrent task on
        the event loop for the duration.
        """
        loop_thread = threading.get_ident()
        worker_threads: list[int] = []
        real_hashpw = bcrypt.hashpw

        def recording_hashpw(password: bytes, salt: bytes) -> bytes:
            digest_bytes = real_hashpw(password, salt)
            # Record after the real bcrypt call completes so work actually ran.
            worker_threads.append(threading.get_ident())
            return digest_bytes

        monkeypatch.setattr(security.bcrypt, "hashpw", recording_hashpw)

        digest = await security.hash_password_async(uuid.uuid4().hex)

        assert digest.startswith("$2")
        assert len(worker_threads) == 1, "expected exactly one bcrypt.hashpw call"
        assert worker_threads[0] != loop_thread, (
            f"bcrypt.hashpw ran on the event loop thread ({loop_thread}) "
            "instead of a worker thread"
        )

    async def test_verify_does_not_block_the_event_loop(self, monkeypatch):
        """Verification must run on a worker thread, not the event loop thread."""
        raw = uuid.uuid4().hex
        digest = security.hash_password(raw)
        loop_thread = threading.get_ident()
        worker_threads: list[int] = []
        real_checkpw = bcrypt.checkpw

        def recording_checkpw(password: bytes, hashed: bytes) -> bool:
            matched_result = real_checkpw(password, hashed)
            # Record after the real bcrypt call so malformed digests are not counted.
            worker_threads.append(threading.get_ident())
            return matched_result

        monkeypatch.setattr(security.bcrypt, "checkpw", recording_checkpw)

        matched = await security.verify_password_async(raw, digest)

        assert matched is True
        assert len(worker_threads) == 1, "expected exactly one bcrypt.checkpw call"
        assert worker_threads[0] != loop_thread, (
            f"bcrypt.checkpw ran on the event loop thread ({loop_thread}) "
            "instead of a worker thread"
        )


def _cost(digest: str) -> int:
    """The cost factor in ``$2b$<cost>$...``."""
    return int(digest.split("$")[2])


class TestConstantWorkOnTheMissPath:
    """`verify_or_dummy` must pay the bcrypt cost even with no stored digest.

    `if principal is None or not verify_password(...)` short-circuits before
    bcrypt on the miss path, so an unknown username answers ~220 ms faster than a
    wrong password. That difference is remotely measurable and enumerates accounts.
    """

    async def test_absent_principal_still_costs_a_verification(self, monkeypatch):
        """Counted, not timed: a clock also measures whatever else the machine does."""
        checked: list[str] = []
        real_checkpw = bcrypt.checkpw

        def recording_checkpw(password: bytes, digest: bytes) -> bool:
            matched = real_checkpw(password, digest)
            # Only now: bcrypt refuses a malformed digest at once, without the work.
            checked.append(digest.decode())
            return matched

        monkeypatch.setattr(security.bcrypt, "checkpw", recording_checkpw)
        stored = security.hash_password(uuid.uuid4().hex)

        await security.verify_or_dummy("guess", stored)
        present = list(checked)
        checked.clear()
        await security.verify_or_dummy("guess", None)
        absent = list(checked)

        assert present == [stored]
        assert len(absent) == 1, "no verification ran for an absent principal"
        # One check is only as slow as the digest it runs against.
        assert _cost(absent[0]) == _cost(stored)

    async def test_absent_principal_returns_false(self):
        assert await security.verify_or_dummy("anything", None) is False

    async def test_present_principal_still_verifies_correctly(self):
        raw = uuid.uuid4().hex
        digest = await security.hash_password_async(raw)
        assert await security.verify_or_dummy(raw, digest) is True
        assert await security.verify_or_dummy(uuid.uuid4().hex, digest) is False


class TestSyncHelpersRemain:
    """The sync helpers stay importable — Alembic seeds and CLI tooling use them
    outside an event loop, where offloading would be pointless."""

    def test_sync_round_trip(self):
        raw = uuid.uuid4().hex
        assert security.verify_password(raw, security.hash_password(raw)) is True


@pytest.mark.parametrize("stored", ["", "not-a-bcrypt-digest"])
async def test_verify_or_dummy_tolerates_a_malformed_digest(stored):
    """A corrupted stored value must fail closed, not raise — bcrypt raises
    ValueError on a malformed salt, which would surface as a 500 on login."""
    assert await security.verify_or_dummy("guess", stored) is False


def test_the_digest_follows_the_stored_hash_and_the_key():
    """The same password hashed again is another credential: the salt differs."""
    first, second = security.hash_password("secret"), security.hash_password("secret")

    digest = security.credential_digest(first, key="k1")

    assert digest == security.credential_digest(first, key="k1")
    assert digest != security.credential_digest(second, key="k1")
    assert digest != security.credential_digest(first, key="k2")
    assert first not in digest
