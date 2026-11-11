"""Session list / detail first_template_name (Issue #115) tests.

Covers:
- the list item's first_template_name shapes: null when no turn carries a
  template (no turn at all / only single turns); the first turn's template
  name when the session was published in template mode;
- the first turn wins: later turns (orchestrated with another template, or
  single turns) do not change the reading — the earliest turn by created_at
  decides;
- the detail and rename responses carry the same field with the same reading.
"""

from __future__ import annotations

import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.ids import now_ts

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # a real existing directory (for the workdir existence validation)


def fake_config(podium_config):
    """baton_exec points at the controlled script."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


async def insert_turn(
    store,
    sid: str,
    turn_id: str,
    created_at: str,
    *,
    mode: str = "single",
    template_name: str | None = None,
) -> None:
    """Insert one terminal turn row (the reading only depends on created_at ordering)."""
    await store.insert_turn(
        turn_id=turn_id,
        session_id=sid,
        provider="fake",
        agent=None,
        workdir=WORKDIR,
        prompt_blocks=[{"type": "text", "text": "t"}],
        status="completed",
        created_at=created_at,
        mode=mode,
        template_name=template_name,
    )


@pytest.mark.asyncio
async def test_list_sessions_first_template_name_shapes(podium_config) -> None:
    """List item first_template_name: null (no turn / only single turns) / the first
    orchestrated turn's template name (the template-mode session shape, Issue #115)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid_idle = await make_session(pod.store)  # no turn
        sid_single = await make_session(pod.store)  # only single turns (no template)
        sid_template = await make_session(pod.store)  # first turn is orchestrated
        await insert_turn(pod.store, sid_single, "tn_s1", "2026-11-11T00:00:00.000Z")
        await insert_turn(
            pod.store,
            sid_template,
            "tn_t1",
            "2026-11-11T00:00:00.000Z",
            mode="orchestrated",
            template_name="Archetector",
        )
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions?limit=50") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        items = {item["session_id"]: item for item in body["items"]}
        # no turn -> null
        assert items[sid_idle]["first_template_name"] is None
        # only single turns -> null (template_name only lands on orchestrated turns)
        assert items[sid_single]["first_template_name"] is None
        # the first turn is orchestrated -> its template name
        assert items[sid_template]["first_template_name"] == "Archetector"


@pytest.mark.asyncio
async def test_list_sessions_first_template_name_first_turn_wins(podium_config) -> None:
    """Multiple turns per session: the earliest turn decides; later turns (another
    template / single turns) do not change the reading."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid_switch = await make_session(pod.store)  # template -> another template
        sid_mixed = await make_session(pod.store)  # template -> single
        await insert_turn(
            pod.store,
            sid_switch,
            "tn_old",
            "2026-11-11T00:00:00.000Z",
            mode="orchestrated",
            template_name="Alpha",
        )
        await insert_turn(
            pod.store,
            sid_switch,
            "tn_new",
            "2026-11-11T00:00:01.000Z",
            mode="orchestrated",
            template_name="Beta",
        )
        await insert_turn(
            pod.store,
            sid_mixed,
            "tn_first",
            "2026-11-11T00:00:00.000Z",
            mode="orchestrated",
            template_name="Archetector",
        )
        await insert_turn(pod.store, sid_mixed, "tn_later", "2026-11-11T00:00:01.000Z")
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions?limit=50") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        items = {item["session_id"]: item for item in body["items"]}
        # the earliest turn's template name (created_at ascending; the latest turn does not win)
        assert items[sid_switch]["first_template_name"] == "Alpha"
        # later single turn does not change the reading
        assert items[sid_mixed]["first_template_name"] == "Archetector"


@pytest.mark.asyncio
async def test_session_detail_and_rename_carry_first_template_name(podium_config) -> None:
    """Detail and rename responses carry the same first_template_name with the same
    reading as the list (the session object keeps one shape everywhere)."""
    async with running_podium(fake_config(podium_config)) as pod:
        sid = await make_session(pod.store)
        await insert_turn(
            pod.store,
            sid,
            "tn_detail",
            now_ts(),
            mode="orchestrated",
            template_name="Archetector",
        )
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/sessions/{sid}") as resp:
                assert resp.status == 200
                detail = await resp.json()
            assert detail["first_template_name"] == "Archetector"
            async with session.patch(
                f"{pod.base_url}/api/sessions/{sid}", json={"title": "renamed"}
            ) as resp:
                assert resp.status == 200
                renamed = await resp.json()
            assert renamed["first_template_name"] == "Archetector"
