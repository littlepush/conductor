"""Activation registration tests (orchestration milestone T1, design doc §4.1 / §8.2).

Covers: each transition hit writes one job_activations row (row count equals the number of transition entries),
the state enum (pending -> entered), wave_seq vs seq registration order, transition audit rows and activation
rows committed in the same transaction (a mid-construction failure asserts neither row exists), the store's
pending-activation query helper (the carrier for T2 resume reconstruction; T1 only tests it directly).
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from test_engine import FakeRunner

from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage fixture: the connection is closed at test end."""
    db = Database(tmp_path / "activations.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def make_turn(store: Store, turn_id: str) -> None:
    await store.insert_session(session_id="cs_act", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_act",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )


async def run_engine(store: Store, template: dict) -> str:
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    runner = FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_act",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        default_provider="fake",
    )
    return turn_id


# ---- transactionality (store layer) ----


@pytest.mark.asyncio
async def test_transition_and_activations_commit_together(store) -> None:
    """Normal path: the transition audit row and the activation row land in the database together; returns the activation row id."""
    ids = await store.record_transition_with_activations(
        turn_id="turn_x",
        from_job_id="job_a",
        step_id="a",
        matched=0,
        detail_json="{}",
        next_step_id="b",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": "job_a",
                "target_step_id": "b",
                "state": "pending",
                "created_at": now_ts(),
            }
        ],
    )
    transitions = await store.list_job_transitions_by_turn("turn_x")
    activations = await store.list_job_activations_by_turn("turn_x")
    assert len(transitions) == 1
    assert len(activations) == 1
    assert ids == [activations[0]["id"]]
    assert activations[0]["state"] == "pending"
    assert activations[0]["target_step_id"] == "b"


@pytest.mark.asyncio
async def test_transition_and_activations_rollback_together(store) -> None:
    """Transactionality (§4.1): when the activation write fails midway, neither the audit row nor the activation row exists."""
    with pytest.raises(KeyError):
        await store.record_transition_with_activations(
            turn_id="turn_y",
            from_job_id="job_a",
            step_id="a",
            matched=0,
            detail_json="{}",
            next_step_id="b",
            created_at=now_ts(),
            activations=[
                {
                    "seq": 1,
                    "wave_seq": 1,
                    "source_job_id": "job_a",
                    "target_step_id": "b",
                    "state": "pending",
                    "created_at": now_ts(),
                },
                # a missing field -> KeyError on the second insert, triggering a full rollback
                {"seq": 2},
            ],
        )
    assert await store.list_job_transitions_by_turn("turn_y") == []
    assert await store.list_job_activations_by_turn("turn_y") == []


# ---- engine registration (behavior unchanged, one extra row) ----


@pytest.mark.asyncio
async def test_each_transition_hit_writes_one_activation(store) -> None:
    """Two linear steps: the a->b hit writes one activation (pending -> entered); b->null finishing writes none."""
    turn_id = await run_engine(
        store,
        {
            "name": "t",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "do A",
                    "routing": [{"when": True, "to": "b"}],
                },
                "b": {
                    "provider": "fake",
                    "config": "do B",
                    "routing": [{"when": True, "to": "end"}],
                },
            },
        },
    )
    activations = await store.list_job_activations_by_turn(turn_id)
    transitions = await store.list_job_transitions_by_turn(turn_id)
    # two transition evaluations, one step-entry hit -> one activation row
    assert len(transitions) == 2
    assert len(activations) == 1
    act = activations[0]
    # T2 wave semantics: a single-target arrival belongs to the wave of the source job (the entry first job is wave 0)
    assert act["wave_seq"] == 0
    assert act["target_step_id"] == "b"
    assert act["state"] == "entered"
    assert act["source_job_id"] == transitions[0]["from_job_id"]
    assert transitions[0]["next_step_id"] == "b"


@pytest.mark.asyncio
async def test_activation_states_and_ordering_across_rework(store) -> None:
    """Rework loop: each round's hit writes one row, seq increases monotonically, and every state is entered."""
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    runner = FakeRunner(store)

    runner.script("step", "a", (["A1"], "completed"), (["A2"], "completed"))
    runner.script("step", "b", (["retry"], "completed"), (["completed"], "completed"))
    runner.script("formatter", "b__formatter", {"submit": "retry"}, {"submit": "completed"})
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)  # the formatter submit simulation needs the engine's receiving endpoint
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_act",
        template={
            "name": "t",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "do A",
                    "routing": [{"when": True, "to": "b"}],
                },
                "b": {
                    "provider": "fake",
                    "config": "do B",
                    "outputs": [
                        {
                            "name": "verdict",
                            "format": {"type": "enum", "values": ["retry", "completed"]},
                        }
                    ],
                    "routing": [
                        {
                            "when": [{"output": "verdict", "op": "match", "value": "retry"}],
                            "to": "a",
                        },
                        {"when": "otherwise", "to": "end"},
                    ],
                },
            },
        },
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        default_provider="fake",
    )
    activations = await store.list_job_activations_by_turn(turn_id)
    assert [act["target_step_id"] for act in activations] == ["b", "a", "b"]
    assert [act["seq"] for act in activations] == [1, 2, 3]
    # T2 wave semantics: waves are only created by fan-out evaluations; the rework loop is all single-target
    # hits, so the arrival belongs to the source job's wave (the entry chain is wave 0) and does not increase per hit
    assert [act["wave_seq"] for act in activations] == [0, 0, 0]
    assert all(act["state"] == "entered" for act in activations)


@pytest.mark.asyncio
async def test_history_choice_is_atomic_and_activation_is_immutable(store) -> None:
    turn_id = new_turn_id()
    await make_turn(store, turn_id)

    async def register(mode, seq, fail=False):
        activation = {
            "seq": seq,
            "wave_seq": 1,
            "source_job_id": "source",
            "target_step_id": "work",
            "state": "pending",
            "created_at": now_ts(),
            "history_key": "agent:work",
            "conversation_default": "work",
            "conversation_mode": mode,
        }
        return await store.record_transition_with_activations(
            turn_id=turn_id,
            from_job_id="source",
            step_id="source",
            matched=0,
            detail_json="{}",
            next_step_id="work",
            created_at=now_ts(),
            activations=[activation, {}] if fail else [activation],
        )

    first = (await register("new", 1))[0]
    history = await store.activation_conversation(first)
    assert history.startswith("cv_")
    with pytest.raises(KeyError):
        await register("new", 2, fail=True)
    assert await store.reuse_conversation("cs_act", "agent:work", "work") == history
    second = (await register("new", 2))[0]
    changed = await store.activation_conversation(second)
    assert changed != history
    third = (await register("reuse", 3))[0]
    assert await store.activation_conversation(third) == changed
    assert await store.activation_conversation(first) == history
    await store.save_sub_template_history("cs_act", turn_id, "work#1", history)
    await store.save_sub_template_history("cs_act", turn_id, "work#1", changed)
    assert await store.sub_template_histories("cs_act", turn_id) == {"work#1": history}
    await store.delete_session_cascade("cs_act")
    assert await store.sub_template_histories("cs_act", turn_id) == {}
    assert await store.reuse_conversation("cs_act", "agent:work", "work") == "work"
