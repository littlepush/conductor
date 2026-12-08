from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from podium.provider_checkpoint import (
    CheckpointReference,
    ProviderCheckpointManager,
    ProviderStateError,
)


def empty_reference(image_id: str) -> CheckpointReference:
    return CheckpointReference(
        generation=None,
        manifest_sha256=None,
        bindings=(),
        base_image_id=image_id,
        provider_versions={"codex": "1.2.3", "opencode": "2.3.4"},
        has_prior_execution=False,
    )


@pytest.mark.asyncio
async def test_checkpoint_round_trip_uses_local_provider_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable_path_chmod(*_args: object, **_kwargs: object) -> None:
        raise NotImplementedError("path chmod is unavailable")

    monkeypatch.setattr(os, "chmod", unavailable_path_chmod)
    session_id = str(uuid4())
    task_id = str(uuid4())
    image_id = str(uuid4())
    shared = tmp_path / "shared"
    first = ProviderCheckpointManager(
        runtime_root=tmp_path / "pod-a",
        checkpoint_root=shared,
    )
    home = first.provider_home(session_id)
    await first.restore(session_id, str(home), empty_reference(image_id))
    environment = first.environment(session_id)
    assert environment["HOME"] == str(home / "home")
    assert environment["XDG_CACHE_HOME"] == str(home / "xdg/cache")
    assert set(environment.values()) == {
        str(home / "home"),
        str(home / "codex"),
        str(home / "xdg/data"),
        str(home / "xdg/state"),
        str(home / "xdg/config"),
        str(home / "xdg/cache"),
    }
    (home / "codex/session.json").write_text('{"thread":"one"}', encoding="utf-8")
    database = home / "xdg/data/opencode/opencode.db"
    database.parent.mkdir(parents=True)
    database.write_bytes(b"sqlite-state")
    (home / "codex/auth.json").write_text("secret", encoding="utf-8")
    (home / "logs").mkdir()
    (home / "logs/provider.log").write_text("log", encoding="utf-8")
    (home / "xdg/state/current").symlink_to("../data/opencode")
    bindings = [
        {
            "provider": "codex",
            "conversation": "main",
            "agent_session_id": "thread-one",
        },
        {
            "provider": "opencode",
            "conversation": "build",
            "agent_session_id": "session-two",
        },
    ]

    artifact = await first.save(
        site_session_id=session_id,
        task_id=task_id,
        owner_epoch=7,
        base_image_id=image_id,
        provider_versions={"codex": "1.2.3", "opencode": "2.3.4"},
        bindings=bindings,
    )

    generation_root = shared / session_id / artifact.generation
    assert generation_root.is_dir()
    assert not (generation_root / "codex/auth.json").exists()
    assert not (generation_root / "logs").exists()
    manifest = json.loads((generation_root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["owner_epoch"] == 7
    assert manifest["task_id"] == task_id
    assert manifest["bindings"] == bindings

    second = ProviderCheckpointManager(
        runtime_root=tmp_path / "pod-b",
        checkpoint_root=shared,
    )
    second_home = second.provider_home(session_id)
    reference = CheckpointReference(
        generation=artifact.generation,
        manifest_sha256=artifact.manifest_sha256,
        bindings=artifact.bindings,
        base_image_id=image_id,
        provider_versions={"codex": "1.2.3", "opencode": "2.3.4"},
        has_prior_execution=True,
    )
    restored = await second.restore(session_id, str(second_home), reference)

    assert restored.bindings == artifact.bindings
    assert (second_home / "codex/session.json").read_text(encoding="utf-8") == ('{"thread":"one"}')
    assert (second_home / "xdg/data/opencode/opencode.db").read_bytes() == b"sqlite-state"
    assert (second_home / "xdg/state/current").readlink() == Path("../data/opencode")
    assert str(second_home).startswith(str(tmp_path / "pod-b"))
    assert not str(second_home).startswith(str(shared))


@pytest.mark.asyncio
async def test_restore_rejects_corruption_without_replacing_local_state(tmp_path: Path) -> None:
    session_id = str(uuid4())
    task_id = str(uuid4())
    image_id = str(uuid4())
    shared = tmp_path / "shared"
    source = ProviderCheckpointManager(
        runtime_root=tmp_path / "source",
        checkpoint_root=shared,
    )
    source_home = source.provider_home(session_id)
    await source.restore(session_id, str(source_home), empty_reference(image_id))
    state_file = source_home / "codex/session.json"
    state_file.write_text("confirmed", encoding="utf-8")
    artifact = await source.save(
        site_session_id=session_id,
        task_id=task_id,
        owner_epoch=1,
        base_image_id=image_id,
        provider_versions={"codex": "1.2.3", "opencode": "2.3.4"},
        bindings=[],
    )
    (shared / session_id / artifact.generation / "codex/session.json").write_text(
        "corrupt", encoding="utf-8"
    )

    target = ProviderCheckpointManager(
        runtime_root=tmp_path / "target",
        checkpoint_root=shared,
    )
    target_home = target.provider_home(session_id)
    target_home.mkdir(parents=True)
    (target_home / "keep.txt").write_text("local", encoding="utf-8")
    reference = CheckpointReference(
        generation=artifact.generation,
        manifest_sha256=artifact.manifest_sha256,
        bindings=(),
        base_image_id=image_id,
        provider_versions={"codex": "1.2.3", "opencode": "2.3.4"},
        has_prior_execution=True,
    )

    with pytest.raises(ProviderStateError, match="verification failed"):
        await target.restore(session_id, str(target_home), reference)

    assert (target_home / "keep.txt").read_text(encoding="utf-8") == "local"


@pytest.mark.asyncio
async def test_empty_restore_refuses_lost_prior_state(tmp_path: Path) -> None:
    session_id = str(uuid4())
    image_id = str(uuid4())
    manager = ProviderCheckpointManager(
        runtime_root=tmp_path / "runtime",
        checkpoint_root=tmp_path / "shared",
    )
    reference = CheckpointReference(
        generation=None,
        manifest_sha256=None,
        bindings=(),
        base_image_id=image_id,
        provider_versions={"codex": "1.2.3"},
        has_prior_execution=True,
    )

    with pytest.raises(ProviderStateError) as unavailable:
        await manager.restore(session_id, str(manager.provider_home(session_id)), reference)

    assert unavailable.value.code == "session_state_unavailable"


@pytest.mark.asyncio
async def test_checkpoint_rejects_symlink_leaving_provider_home(tmp_path: Path) -> None:
    session_id = str(uuid4())
    image_id = str(uuid4())
    manager = ProviderCheckpointManager(
        runtime_root=tmp_path / "runtime",
        checkpoint_root=tmp_path / "shared",
    )
    home = manager.provider_home(session_id)
    await manager.restore(session_id, str(home), empty_reference(image_id))
    (home / "codex/outside").symlink_to("../../../outside")

    with pytest.raises(ProviderStateError, match="leaves the provider directory"):
        await manager.save(
            site_session_id=session_id,
            task_id=str(uuid4()),
            owner_epoch=1,
            base_image_id=image_id,
            provider_versions={"codex": "1.2.3"},
            bindings=[],
        )

    assert list((tmp_path / "shared" / session_id).iterdir()) == []
