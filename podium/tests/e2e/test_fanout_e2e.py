"""T2 fan-out end-to-end tests (design doc §4.2.6 / §4.2.7 / §8.3 verification item 16).

The real baton process + the WS-controlled baton full chain:
- §4.2.6 competition mode (fixed fan-out via to lists): brief -> [plan_a, plan_b] -> judge convergence
  (the two-source second section) -> best-pick wrap-up;
- §4.2.7 tag routing (contains + continue, the data decides the subset): each of the three tag shapes runs once
  (double hit / single hit / empty list falling to otherwise) + the always-archive variant;
- the four-party review scenario rewritten as a fan-out expression: archer plans -> [faker_review,
  dalaran_review] -> clara arbitrates.
"""

from __future__ import annotations

import json

import pytest

from conftest import create_template_for_test, make_session, running_podium

from .test_orchestration_e2e import (
    get_jobs,
    http_json,
    orch_config,
    publish,
    wait_turn_terminal,
    write_scripts,
)


def job_prompt_text(row: dict) -> str:
    """A step job's prompt_json is the list of delivered blocks (since W3): all text blocks are concatenated for the assertion.
    A formatter job's prompt_json is the plain prompt text (the output-submit model) — returned as-is."""
    try:
        blocks = json.loads(row["prompt_json"])
    except json.JSONDecodeError:
        return row["prompt_json"]
    return "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")


# ---- §4.2.6 competition mode ----

COMPETE = {
    "name": "compete-serial",
    "entry": "brief",
    "final_response": {"artifact": "judge.step_response"},
    "steps": {
        "brief": {
            "provider": "fake",
            "config": "please rose harbor flint snow task wood meadow fog orchid",
            "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
        },
        "plan_a": {
            "provider": "fake",
            "config": "violet grove mist moon",
            "routing": [{"when": True, "to": "judge"}],
        },
        "plan_b": {
            "provider": "fake",
            "config": "lake dune cloud spring",
            "routing": [{"when": True, "to": "judge"}],
        },
        "judge": {
            "provider": "fake",
            "extra_inputs": ["plan_a.step_response", "plan_b.step_response"],
            "config": "dawn olive ridge stone",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {"type": "enum", "values": ["selected", "reject all"]},
                }
            ],
            "routing": [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "selected"}],
                    "to": "end",
                },
                {"when": "otherwise", "to": "manual_review"},
            ],
        },
        "manual_review": {"provider": "fake", "config": "human dune brook cloud willow"},
    },
}


@pytest.mark.asyncio
async def test_compete_fanout_e2e(podium_config, tmp_path) -> None:
    """The competition-mode full flow: fixed fan-out -> the two branches execute serially -> judge converges with two sources -> best pick."""
    script_dir = tmp_path / "compete-scripts"
    write_scripts(
        script_dir,
        {
            "brief": [{"texts": ["task hazel sun bay fern"], "usage": {"total_tokens": 5}}],
            "plan_a": [{"texts": ["plan A full text"], "usage": {"total_tokens": 7}}],
            "plan_b": [{"texts": ["plan B full text"], "usage": {"total_tokens": 6}}],
            "judge": [
                {
                    "texts": ["review: harbor fir pine thorn A\nVERDICT: selected"],
                    "usage": {"total_tokens": 9},
                }
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await create_template_for_test(pod, COMPETE)
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "compete-serial")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail
        # final_response = judge's artifact (the best-pick conclusion)
        assert detail["response"] == "review: harbor fir pine thorn A\nVERDICT: selected"
        # The serial execution order = the activation order (the to-list declaration order: plan_a before plan_b)
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
            ("brief", 1),
            ("plan_a", 1),
            ("plan_b", 1),
            ("judge", 1),
        ]
        # The artifacts: the two branches' built-in response entries (protocol v4)
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {a["name"]: a for a in arts["items"]}
        assert by_name["plan_a.step_response"]["content"] == "plan A full text"
        assert by_name["plan_b.step_response"]["content"] == "plan B full text"
        # The activation registry: the turn-start activation for brief, the two
        # fan-out targets, and judge's two arrivals.
        rows = await pod.store.list_job_activations_by_turn(turn_id)
        assert [(r["target_step_id"], r["wave_seq"], r["state"]) for r in rows] == [
            ("brief", 0, "entered"),
            ("plan_a", 1, "entered"),
            ("plan_b", 1, "entered"),
            ("judge", 1, "entered"),
            ("judge", 1, "entered"),
        ]

        judge_row = await pod.store.get_job(
            [j for j in jobs if j["kind"] == "step" and j["step_id"] == "judge"][0]["job_id"]
        )
        judge_prompt = job_prompt_text(judge_row)
        assert "# Input Data" not in judge_prompt
        assert "# Additional Input: plan\\_a\\.step\\_response\nplan A full text" in judge_prompt
        assert "# Additional Input: plan\\_b\\.step\\_response\nplan B full text" in judge_prompt


# ---- §4.2.7 tag routing ----


def tag_dispatch_template(always_variant: bool = False) -> dict:
    """Tag routing (v4): the routing lives on the step's single table with contains atoms
    over the list entry; the archive variant spells the unconditional parallel branch via
    to lists on every rule (when=true cannot share a table with conditional rules)."""
    tags_routing = [
        {
            "when": [{"output": "tags", "op": "contains", "value": "risk"}],
            "continue": True,
            "to": "risk_check",
        },
        {
            "when": [{"output": "tags", "op": "contains", "value": "compliant"}],
            "continue": True,
            "to": "compliance_review",
        },
        {"when": "otherwise", "to": "summarize"},
    ]
    if always_variant:
        # the always-archive variant: archive rides every exit path as a to-list member
        tags_routing = [
            {
                "when": [{"output": "tags", "op": "contains", "value": "risk"}],
                "continue": True,
                "to": ["risk_check", "archive"],
            },
            {
                "when": [{"output": "tags", "op": "contains", "value": "compliant"}],
                "continue": True,
                "to": ["compliance_review", "archive"],
            },
            {"when": "otherwise", "to": ["archive", "summarize"]},
        ]
    steps = {
        "analyze": {
            "provider": "fake",
            "config": "linden snow coral sand",
            "outputs": [{"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}],
            "routing": tags_routing,
        },
        "risk_check": {
            "provider": "fake",
            "config": "dune wind lake blue",
            "routing": [{"when": True, "to": "summarize"}],
        },
        "compliance_review": {
            "provider": "fake",
            "config": "birch fog sage jade",
            "routing": [{"when": True, "to": "summarize"}],
        },
        "summarize": {
            "provider": "fake",
            "config": "summary output final sand forest field fir",
            "extra_inputs": [
                "analyze.step_response",
                "risk_check.step_response",
                "compliance_review.step_response",
            ],
        },
    }
    if always_variant:
        steps["archive"] = {
            "provider": "fake",
            "config": "cliff vale linden moon",
            "routing": [{"when": True, "to": "summarize"}],
        }
    name = "tag-dispatch" + ("-always" if always_variant else "")
    return {
        "name": name,
        "entry": "analyze",
        "final_response": {"artifact": "summarize.step_response"},
        "steps": steps,
    }


def analyze_reply(tags: list[str]) -> list[str]:
    payload = json.dumps({"summary": "field ash sage coral", "tags": tags}, ensure_ascii=False)
    return [f"analyze completed\n```json\n{payload}\n```"]


async def run_tag_dispatch(podium_config, tmp_path, *, tags: list[str], always: bool = False):
    template = tag_dispatch_template(always_variant=always)
    script_dir = tmp_path / f"tag-scripts-{len(tags)}-{always}"
    scripts = {
        "analyze": [{"texts": analyze_reply(tags), "usage": {"total_tokens": 8}}],
        # The tags entry's formatter submits the tag list explicitly (the json block in
        # the reply text is an object — the default extraction would not match the list)
        "analyze__formatter": [{"texts": ["fog moss elm pine submit"], "submit": tags}],
    }
    if always:
        scripts["archive"] = [{"texts": ["archived"], "usage": {"total_tokens": 2}}]
    if "risk" in tags:
        scripts["risk_check"] = [{"texts": ["risk report"], "usage": {"total_tokens": 4}}]
    if "compliant" in tags:
        scripts["compliance_review"] = [
            {"texts": ["coral reed pond fog"], "usage": {"total_tokens": 3}}
        ]
    scripts["summarize"] = [{"texts": ["final pond vale coral wave"], "usage": {"total_tokens": 2}}]
    write_scripts(script_dir, scripts)
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await create_template_for_test(pod, template)
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, template["name"])
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        jobs = await get_jobs(pod, session_id, turn_id)
        # The prompt does not enter an API frame (too large); query the store directly
        prompts = {
            job["step_id"]: job_prompt_text(await pod.store.get_job(job["job_id"])) for job in jobs
        }
        return detail, jobs, prompts


@pytest.mark.asyncio
async def test_tag_dispatch_both_tags(podium_config, tmp_path) -> None:
    """Test that tag dispatch both tags."""
    detail, jobs, prompts = await run_tag_dispatch(
        podium_config, tmp_path, tags=["risk", "compliant"]
    )
    assert detail["status"] == "completed", detail
    assert detail["response"] == "final pond vale coral wave"
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("risk_check", 1),
        ("compliance_review", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "# Input Data" not in summarize_prompt
    assert "# Additional Input: risk\\_check\\.step\\_response\nrisk report" in summarize_prompt
    assert (
        "# Additional Input: compliance\\_review\\.step\\_response\ncoral reed pond fog"
        in summarize_prompt
    )


@pytest.mark.asyncio
async def test_tag_dispatch_single_tag(podium_config, tmp_path) -> None:
    """Test that tag dispatch single tag."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=["risk"])
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("risk_check", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "# Additional Input: risk\\_check\\.step\\_response\nrisk report" in summarize_prompt
    assert "compliance_review.step_response" not in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_empty_tags_otherwise(podium_config, tmp_path) -> None:
    """tags = []: no contains hit -> otherwise -> summarize (the second section is analyze)."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=[])
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "analyze completed" in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_always_variant(podium_config, tmp_path) -> None:
    """The always-archive variant: even with tags = [] the archive branch must execute (an unconditional must-run branch)."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=[], always=True)
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("archive", 1),
        ("summarize", 1),
    ]


# ---- The four-party scenario rewritten as a fan-out expression ----


FOUR_PARTY_FANOUT = {
    "name": "four-party-fanout",
    "entry": "archer",
    "final_response": {"artifact": "clara.step_response"},
    "steps": {
        "archer": {
            "provider": "fake",
            "config": "please fern coral linden cedar",
            "routing": [{"when": True, "to": ["faker_review", "dalaran_review"]}],
        },
        "faker_review": {
            "provider": "fake",
            "extra_inputs": ["archer.step_response"],
            "config": "please fern sage glade wood",
            "routing": [{"when": True, "to": "clara"}],
        },
        "dalaran_review": {
            "provider": "fake",
            "extra_inputs": ["archer.step_response"],
            "config": "please wood spring blue sky",
            "routing": [{"when": True, "to": "clara"}],
        },
        "clara": {
            "provider": "fake",
            "extra_inputs": ["faker_review.step_response", "dalaran_review.step_response"],
            "config": "Input information contains both review comments; arbitrate and provide the final conclusion.",
        },
    },
}


@pytest.mark.asyncio
async def test_four_party_fanout_rewrite(podium_config, tmp_path) -> None:
    """The fan-out rewrite of the four-party review scenario: planning -> dual-review fan-out -> arbitration convergence."""
    script_dir = tmp_path / "four-party-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [{"texts": ["vale hill forest fern"], "usage": {"total_tokens": 6}}],
            "faker_review": [{"texts": ["meadow willow cloud vale"], "usage": {"total_tokens": 4}}],
            "dalaran_review": [{"texts": ["cloud ocean stone ash"], "usage": {"total_tokens": 5}}],
            "clara": [{"texts": ["iris meadow ocean oak"], "usage": {"total_tokens": 7}}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await create_template_for_test(pod, FOUR_PARTY_FANOUT)
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "four-party-fanout")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail
        assert detail["response"] == "iris meadow ocean oak"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == [
            "archer",
            "faker_review",
            "dalaran_review",
            "clara",
        ]
        clara_row = await pod.store.get_job(jobs[3]["job_id"])
        clara_prompt = job_prompt_text(clara_row)
        assert (
            "# Additional Input: faker\\_review\\.step\\_response\nmeadow willow cloud vale"
            in clara_prompt
        )
        assert (
            "# Additional Input: dalaran\\_review\\.step\\_response\ncloud ocean stone ash"
            in clara_prompt
        )


# ---- T3 parallelism (§8.4 items 1 / 2 / 10: overlapping true-concurrency intervals) ----

COMPETE_PARALLEL = {
    "name": "compete-parallel",
    "entry": "brief",
    "max_parallel": 4,
    "final_response": {"artifact": "judge.step_response"},
    "steps": {
        # mode=parallel: both branches of brief's fan-out wave are in flight at the same time (real baton processes)
        "brief": {
            "provider": "fake",
            "config": "please rose harbor flint snow task wood meadow fog orchid",
            "mode": "parallel",
            "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
        },
        "plan_a": {
            "provider": "fake",
            "config": "violet grove mist moon",
            "routing": [{"when": True, "to": "judge"}],
        },
        "plan_b": {
            "provider": "fake",
            "config": "lake dune cloud spring",
            "routing": [{"when": True, "to": "judge"}],
        },
        "judge": {
            "provider": "fake",
            "extra_inputs": ["plan_a.step_response", "plan_b.step_response"],
            "config": "dawn olive ridge stone",
            "outputs": [
                {
                    "name": "verdict",
                    "format": {"type": "enum", "values": ["selected", "reject all"]},
                }
            ],
            "routing": [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "selected"}],
                    "to": "end",
                },
                {"when": "otherwise", "to": "end"},
            ],
        },
    },
}


@pytest.mark.asyncio
async def test_compete_parallel_branches_overlap(podium_config, tmp_path) -> None:
    """The parallel version of competition mode (real baton processes, §8.4 items 1 / 2): both branches are in flight
    at the same time (the started_at / finished_at intervals overlap); the multi-source subsection order is
    nondeterministic (expected behavior — only assert that both sources are rendered, with no order assertion —
    item 10)."""
    script_dir = tmp_path / "parallel-scripts"
    write_scripts(
        script_dir,
        {
            "brief": [{"texts": ["task hazel sun bay fern"], "usage": {"total_tokens": 5}}],
            # Each branch sleeps 0.6 seconds: the real processes' execution intervals must overlap
            "plan_a": [
                {
                    "texts": ["plan A full text"],
                    "sleep": 0.6,
                    "usage": {"total_tokens": 7},
                }
            ],
            "plan_b": [
                {
                    "texts": ["plan B full text"],
                    "sleep": 0.6,
                    "usage": {"total_tokens": 6},
                }
            ],
            "judge": [
                {
                    "texts": ["review: harbor fir pine thorn A\nVERDICT: selected"],
                    "usage": {"total_tokens": 9},
                }
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await create_template_for_test(pod, COMPETE_PARALLEL)
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "compete-parallel")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail
        assert detail["response"] == "review: harbor fir pine thorn A\nVERDICT: selected"
        jobs = await get_jobs(pod, session_id, turn_id)
        by_step = {j["step_id"]: j for j in jobs if j["kind"] == "step"}
        a_start = by_step["plan_a"]["started_at"]
        a_finish = by_step["plan_a"]["finished_at"]
        b_start = by_step["plan_b"]["started_at"]
        b_finish = by_step["plan_b"]["finished_at"]
        assert a_start < b_finish and b_start < a_finish  # overlapping intervals = true concurrency
        # judge renders both sources (under parallelism the subsection order = the completion-evaluation order, nondeterministic)
        judge_row = await pod.store.get_job(by_step["judge"]["job_id"])
        judge_prompt = job_prompt_text(judge_row)
        assert "# Additional Input: plan\\_a\\.step\\_response\nplan A full text" in judge_prompt
        assert "# Additional Input: plan\\_b\\.step\\_response\nplan B full text" in judge_prompt
