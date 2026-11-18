"""Artifact consume semantics tests (schema v17): the cohort-scoped consumption of consume=once values.

Covers: the first prompt read marks the reader cohort (the reading activation plus
the alive siblings) / cohort members still see the value (parallel siblings, the
same-activation rerun) / activations created later see it as absent / a reader
without an activation id only gets an unconsumed value / a new write re-arms the
slot / consume=always never expires / append+once takes the whole accumulation
once / chain reads (the mark lives on the row's own turn; a consumed newest row
does not fall through to an older turn's row) / the idempotent earliest mark.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio

from podium.conductor import artifacts as artifacts_mod
from podium.db import Database
from podium.ids import now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    """Storage (closed at test end so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "artifacts.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def write(
    store: Store,
    name: str,
    content: str,
    *,
    consume: str = "always",
    update_mode: str = "overwrite",
    turn_id: str = "t1",
) -> None:
    await artifacts_mod.write_artifact(
        store,
        turn_id=turn_id,
        session_id="s1",
        name=name,
        job_id="j1",
        content=content,
        formatted=False,
        format_spec=None,
        update_mode=update_mode,
        consume=consume,
        created_at=now_ts(),
    )


async def read(
    store: Store,
    name: str,
    reader: int | None,
    *,
    chain: list[str] | None = None,
    live: set[int] | None = None,
):
    return await artifacts_mod.read_artifact_for_prompt(
        store,
        chain or ["t1"],
        name,
        reader_activation_id=reader,
        live_activation_ids=live,
    )


@pytest.mark.asyncio
async def test_artifact_byte_limit_can_be_increased_or_disabled(store: Store) -> None:
    try:
        artifacts_mod.configure_artifact_byte_limit(5)
        with pytest.raises(artifacts_mod.ArtifactOverflow, match="PODIUM_MAX_ARTIFACT_BYTES"):
            await write(store, "limited", "123456")
        artifacts_mod.configure_artifact_byte_limit(10)
        await write(store, "limited", "123456")
        artifacts_mod.configure_artifact_byte_limit(None)
        await write(store, "limited", "789012", update_mode="append")
    finally:
        artifacts_mod.configure_artifact_byte_limit(2 * 1024 * 1024)


@pytest.mark.asyncio
async def test_once_first_read_marks_cohort_and_members_reread(store: Store) -> None:
    """The first read (activation 3, with siblings 4/5 alive) returns the value and marks the
    cohort; the siblings and a same-activation rerun still see it."""
    await write(store, "opinion", "v1", consume="once")
    assert await read(store, "opinion", 3, live={4, 5}) == "v1"
    row = await store.get_artifact("t1", "opinion")
    assert set(json.loads(row["consumed_cohort"])) == {"t1#3", "t1#4", "t1#5"}
    assert row["consumed_at"] is not None
    # 同批的并行兄弟与同激活重跑都拿得到
    assert await read(store, "opinion", 4) == "v1"
    assert await read(store, "opinion", 3) == "v1"


@pytest.mark.asyncio
async def test_once_later_activation_sees_absent(store: Store) -> None:
    """A value consumed by cohort {3} reads as absent for an activation created later."""
    await write(store, "opinion", "v1", consume="once")
    await read(store, "opinion", 3)
    assert await read(store, "opinion", 6) is None


@pytest.mark.asyncio
async def test_once_reader_without_activation_only_gets_unconsumed(store: Store) -> None:
    """A reader without an activation id (an entry / continuation start item) only gets an
    unconsumed value; after a cohort consumed it, such a reader sees nothing."""
    await write(store, "opinion", "v1", consume="once")
    assert await read(store, "opinion", None) == "v1"  # 未消费：可读并标记（空批 + 本读取方）
    await write(store, "opinion", "v2", consume="once")  # 重写清标记
    await read(store, "opinion", 2)
    assert await read(store, "opinion", None) is None


@pytest.mark.asyncio
async def test_new_write_rearms_slot(store: Store) -> None:
    """A new write clears the consumption mark: the fresh value is readable again even after the old one was consumed."""
    await write(store, "opinion", "v1", consume="once")
    await read(store, "opinion", 3)
    await write(store, "opinion", "v2", consume="once")
    row = await store.get_artifact("t1", "opinion")
    assert row["consumed_cohort"] is None
    assert await read(store, "opinion", 4) == "v2"


@pytest.mark.asyncio
async def test_check_version_does_not_consume_and_each_write_changes_version(store: Store) -> None:
    await write(store, "todos", '["one"]', consume="once")
    first = await artifacts_mod.check_version(store, ["t1"], "todos", reader_activation_id=1)
    assert first is not None
    assert (await store.get_artifact("t1", "todos"))["consumed_cohort"] is None
    assert await artifacts_mod.read_artifact_versioned(
        store, ["t1"], "todos", reader_activation_id=1
    ) == ('["one"]', first)
    assert (
        await artifacts_mod.check_version(store, ["t1"], "todos", reader_activation_id=1) == first
    )
    assert await artifacts_mod.check_version(store, ["t1"], "todos", reader_activation_id=2) is None
    await write(store, "todos", '["one"]', consume="once")
    second = await artifacts_mod.check_version(store, ["t1"], "todos", reader_activation_id=2)
    assert second is not None and second != first
    assert (await store.get_artifact("t1", "todos"))["consumed_cohort"] is None


@pytest.mark.asyncio
async def test_always_never_expires(store: Store) -> None:
    """A consume=always row returns its value to any reader and never gets a consumption mark (the default)."""
    await write(store, "design", "full text")  # consume omitted = always
    for reader in (1, 2, 9):
        assert await read(store, "design", reader) == "full text"
    row = await store.get_artifact("t1", "design")
    assert row["consumed_cohort"] is None
    assert row["consume"] == "always"


@pytest.mark.asyncio
async def test_append_once_takes_whole_accumulation(store: Store) -> None:
    """append + consume=once: two writes accumulate; one cohort's read takes the whole batch;
    a later activation sees nothing."""
    await write(store, "log", "a", consume="once", update_mode="append")
    await write(store, "log", "b", consume="once", update_mode="append")
    content = await read(store, "log", 2)
    assert content is not None and "a" in content and "b" in content
    assert artifacts_mod.APPEND_SEPARATOR in content
    assert await read(store, "log", 3) is None


@pytest.mark.asyncio
async def test_chain_read_marks_row_of_its_own_turn(store: Store) -> None:
    """A row living on the older turn of a chain: the prompt read marks it there; the newest
    turn without a row falls through."""
    await write(store, "opinion", "v1", consume="once", turn_id="t1")
    content = await read(store, "opinion", 5, chain=["t2", "t1"])
    assert content == "v1"
    assert (await store.get_artifact("t1", "opinion"))["consumed_cohort"] is not None
    assert await store.get_artifact("t2", "opinion") is None


@pytest.mark.asyncio
async def test_consumed_newest_row_does_not_fall_through(store: Store) -> None:
    """A consumed row on the newest turn hides an older turn's write: the latest write
    counts, stale data is not resurrected."""
    await write(store, "opinion", "old", consume="once", turn_id="t1")
    await write(store, "opinion", "new", consume="once", turn_id="t2")
    assert await read(store, "opinion", 1, chain=["t2", "t1"]) == "new"
    # t2 的值被第 1 号激活消费；第 2 号激活读取不回退到 t1 的旧值
    assert await read(store, "opinion", 2, chain=["t2", "t1"]) is None


@pytest.mark.asyncio
async def test_non_consuming_chain_read_ignores_marks(store: Store) -> None:
    """read_artifact_chain (conditions / final_response / the continuation snapshot) never
    consumes and still sees consumed values."""
    await write(store, "opinion", "v1", consume="once")
    await read(store, "opinion", 3)
    assert await artifacts_mod.read_artifact_chain(store, ["t1"], "opinion") == "v1"
    assert (await store.get_artifact("t1", "opinion"))["consumed_cohort"] is not None


@pytest.mark.asyncio
async def test_missing_key_returns_none(store: Store) -> None:
    """A key with no row on the chain reads as None (the omit-if-missing rule)."""
    assert await read(store, "nope", 1) is None


@pytest.mark.asyncio
async def test_earliest_mark_stands(store: Store) -> None:
    """The WHERE guard keeps the earliest mark: a later cohort never overwrites an earlier one."""
    await write(store, "opinion", "v1", consume="once")
    await store.mark_artifact_consumed("t1", "opinion", cohort=[2], consumed_at=now_ts())
    await store.mark_artifact_consumed("t1", "opinion", cohort=[7], consumed_at=now_ts())
    cohort = (await store.get_artifact("t1", "opinion"))["consumed_cohort"]
    assert set(json.loads(cohort)) == {2}


@pytest.mark.asyncio
async def test_once_cohort_ids_are_turn_qualified_issue135(store: Store) -> None:
    """#135：激活编号每 turn 从 0 重计，cohort 身份带 turn 前缀——

    t1 的值被批次 {t1#1} 消费后，t2 接续链上恰好也拿到编号 1 的读者
    不再因裸编号碰撞被误判为同批（已消费值不会对无关读者复活）。"""
    await write(store, "opinion", "v1", consume="once")  # 写在 t1
    await read(store, "opinion", 1, chain=["t1"])  # t1 的批次 {t1#1} 消费
    # t2 的读者编号 1（裸编号与 t1 的批次编号相同）：不可见
    assert await read(store, "opinion", 1, chain=["t2", "t1"]) is None
    # t2 的其他编号也不可见；同批语义只在 t1 内成立
    assert await read(store, "opinion", 2, chain=["t1"]) is None


@pytest.mark.asyncio
async def test_once_legacy_bare_id_marks_match_own_turn_only(store: Store) -> None:
    """旧版本写入的裸编号标记（#135 之前的行）：只在自己的写入 turn 内按原语义匹配。"""
    await write(store, "opinion", "v1", consume="once")
    await store.mark_artifact_consumed("t1", "opinion", cohort=[1, 2], consumed_at=now_ts())
    # 同 turn 的批次成员照旧可见（兼容旧数据）
    assert await read(store, "opinion", 2, chain=["t1"]) == "v1"
    # 接续链上的同编号读者不可见（不再跨 turn 碰撞）
    assert await read(store, "opinion", 2, chain=["t2", "t1"]) is None
