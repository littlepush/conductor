"""The step prompt assembler and the formatter prompt generation (design doc §4.1 / §4.4.3).

A collection of pure functions, doing no IO at all:
- render_step_prompt: the fixed assembly (user input + one section per named
  input value + what you are to do), with a key without a value omitted by
  the caller and an empty input list adding no input sections; an assembled result
  over 1 MiB raises PromptAssemblyError (error_code=prompt_assembly_error);
- render_formatter_prompt: the prompt of the formatter (the formatting
  execution), composed of three parts: "the raw content to format + the
  formatting requirement + what you are to do";
- describe_format_schema: a format declaration -> the structural description
  text (generation rules per type);
- environment_hint_block / append_environment_hint: the execution environment
  hint block appended to every delivered prompt (session / turn / step identity
  + the read-only HTTP query guide and the static SKILL address), so the
  underlying agent can look up the full conversation context on its own and
  fetch the headless HTTP usage guide when needed.

Since the dataflow upgrade, step-to-step data flows only through named
artifacts: the "previous step output" / "upstream step outputs" sections are
gone — a step that wants a predecessor's full response declares the reserved
`<step_id>.step_response` artifact as an input key.

Usage examples:
    prompt = render_step_prompt(
        user_input="tweak the login page",
        config="please review the proposal",
        extra_inputs=[
            ("design.step_response", "the full proposal text...", "Approved plan")
        ],
    )
    blocks = append_environment_hint(
        [{"type": "text", "text": prompt}],
        session_id="cs_x",
        turn_id="tn_x",
        provider="opencode",
        server_base_url="http://127.0.0.1:4099",
        step_id="review",
        turn_number=3,
        job_number=10,
        previous_job_step_id="draft",
    )
"""

from __future__ import annotations

import copy
from typing import Any

from podium import __version__ as CONDUCTOR_VERSION
from podium.conductor.formats import describe_format_schema as describe_format_schema

# The default assembled prompt limit; deployments may change or disable it.
MAX_PROMPT_BYTES: int | None = 1024 * 1024
PROMPT_LIMIT_CONFIG = "PODIUM_MAX_PROMPT_BYTES"

PROMPT_ASSEMBLY_ERROR = "prompt_assembly_error"

# The fixed section headings (§4.1 authoritative format; the original text is kept in templates.md)
HEADING_CURRENT_TURN_INPUT = "# Current Turn Input"
HEADING_USER_INPUT = "# User Input"
HEADING_ADDITIONAL_INPUT = "# Additional Input:"
HEADING_TASK = "# What You Are To Do"

# The fixed section headings and the fixed instruction lines of the formatter prompt (§4.4.3 authoritative original text)
HEADING_RAW_CONTENT = "# Raw Content To Format"
HEADING_FORMAT_REQUIREMENT = "# Format Requirements"


class PromptAssemblyError(Exception):
    """Prompt assembly failure (currently only the over-limit case; the error_code is fixed to prompt_assembly_error)."""

    error_code = PROMPT_ASSEMBLY_ERROR

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def configure_prompt_byte_limit(limit: int | None) -> None:
    """Apply the validated deployment prompt limit; None disables it."""
    global MAX_PROMPT_BYTES
    MAX_PROMPT_BYTES = limit


def _join_sections(sections: list[str]) -> str:
    """Join the sections with a blank line between every two sections."""
    return "\n\n".join(sections)


def escape_additional_input_title(title: str) -> str:
    """Escape every ASCII punctuation character in a prompt title for Markdown."""
    escaped: list[str] = []
    for character in title:
        codepoint = ord(character)
        if (
            0x21 <= codepoint <= 0x2F
            or 0x3A <= codepoint <= 0x40
            or 0x5B <= codepoint <= 0x60
            or 0x7B <= codepoint <= 0x7E
        ):
            escaped.append("\\")
        escaped.append(character)
    return "".join(escaped)


def render_additional_input(*, name: str, content: str, prompt_title: str | None = None) -> str:
    """Render one additional input with its configured title or artifact name."""
    title = name if prompt_title is None else prompt_title
    escaped_title = escape_additional_input_title(title)
    return f"{HEADING_ADDITIONAL_INPUT} {escaped_title}\n{content}"


def ensure_prompt_size(prompt: str) -> None:
    """The 1 MiB length check of the full prompt (including the contract append text) (§4.1 length protection).

    Over the limit raises PromptAssemblyError (no truncation). The contract
    append text is included in this check by the caller after
    append_contract.
    """
    size = len(prompt.encode("utf-8"))
    if MAX_PROMPT_BYTES is not None and size > MAX_PROMPT_BYTES:
        raise PromptAssemblyError(
            f"assembled prompt is too large: total {size} bytes, {PROMPT_LIMIT_CONFIG} is {MAX_PROMPT_BYTES} bytes"
        )


def _check_size(sections: list[tuple[str, str]]) -> str:
    """Over 1 MiB fails (no truncation; counted in UTF-8 bytes).

    sections is a list of (section name, section text including the heading);
    when over the limit, the explanation locates which section is at fault:
    a section over the limit by itself -> report that section's name and size;
    otherwise report the overall over-limit with the name and size of the
    biggest section.
    """
    prompt = _join_sections([text for _, text in sections])
    size = len(prompt.encode("utf-8"))
    if MAX_PROMPT_BYTES is None or size <= MAX_PROMPT_BYTES:
        return prompt
    sizes = [(name, len(text.encode("utf-8"))) for name, text in sections]
    biggest_name, biggest_size = max(sizes, key=lambda item: item[1])
    oversize = [(name, size_) for name, size_ in sizes if size_ > MAX_PROMPT_BYTES]
    if oversize:
        detail = "; ".join(f"section '{name}' is {size_} bytes" for name, size_ in oversize)
    else:
        detail = f"largest section is '{biggest_name}' ({biggest_size} bytes)"
    raise PromptAssemblyError(
        f"assembled prompt is too large: total {size} bytes, {PROMPT_LIMIT_CONFIG} is {MAX_PROMPT_BYTES} bytes ({detail})"
    )


# The authoritative original text of the turn-level bridge background note (§4.11.3, C6; {history_url} is the session history query endpoint)
BRIDGE_NOTE_LINES = (
    "The conversation before this turn ran under a different workflow; this turn follows the new arrangement.",
    "To see the full conversation history before this turn, call GET {history_url} (paginated history messages of this session).",
)
HEADING_PREV_TURN_RESULT = "# Result Of The Previous Turn"
HEADING_BRIDGE_NOTE = "# Background Note"


def render_bridge_sections(*, prev_response: str | None, history_url: str) -> str:
    """The orchestration-switch bridge sections (§4.11.3, inserted after the "user input" section).

    - prev_response non-empty: the "previous task result" section (the full
      final response of the previous turn) + the "background note" section;
    - prev_response empty (a failed / interrupted terminal state): the result
      section is omitted entirely, only the background note remains.
    """
    note = "\n".join(line.replace("{history_url}", history_url) for line in BRIDGE_NOTE_LINES)
    if prev_response:
        return f"{HEADING_PREV_TURN_RESULT}\n{prev_response}\n\n{HEADING_BRIDGE_NOTE}\n{note}"
    return f"{HEADING_BRIDGE_NOTE}\n{note}"


# The heading of the provider-switch continuation note (a separate text block of a
# switched attempt's prompt; the original task text stays the first block)
HEADING_CONTINUATION_NOTE = "# Continuation Note"


def render_continuation_note(
    *,
    previous_provider: str,
    error_summary: str,
    previous_job_id: str,
    session_id: str,
    turn_id: str,
    step_id: str,
    server_base_url: str,
) -> dict[str, str]:
    """The continuation note of a switched attempt (a provider-list candidate taking over after a failed one).

    An independent English text block appended by the caller after the original
    task and the attachment section, before the generic execution rules and the
    environment hint — baton's skill-token translation only reads the first
    text block, so the original task must stay first. The note names the
    previous provider / job / failure reason and the concrete read-only query
    addresses, so the next provider inspects podium's records and the workdir
    before continuing the original objective. Counted within the caller's
    1 MiB prompt-size check.
    """
    base = server_base_url.rstrip("/")
    text = "\n".join(
        [
            HEADING_CONTINUATION_NOTE,
            (
                f"The previous provider, {previous_provider}, stopped before completing this"
                f" step (step {step_id}): {error_summary}. Its job ID is {previous_job_id}."
                " Continue the original step objective above."
            ),
            (
                f"Before taking action, inspect GET {base}/api/sessions/{session_id}/turns/{turn_id}"
                f" and GET {base}/api/sessions/{session_id}/turns/{turn_id}/jobs/{previous_job_id}."
                f" Read GET {base}/api/sessions/{session_id}/turns/{turn_id}/messages for earlier"
                " messages. If tools were used, inspect"
                f" GET {base}/api/sessions/{session_id}/turns/{turn_id}/snapshot for their latest"
                " recorded state; use"
                f" GET {base}/api/sessions/{session_id}/turns/{turn_id}/events?after_seq=0&limit=200"
                " for event order when needed. Check the current workdir for partial changes."
                " Confirm what is done and what remains; do not repeat completed actions"
                " without checking."
            ),
            (
                "If an API request returns 401, do not retry it. Inspect the workdir and use"
                " the available task input; state any uncertainty about earlier actions."
            ),
        ]
    )
    return {"type": "text", "text": text}


# The heading of the fresh-session note (a separate text block of the one
# fresh-native-session fallback attempt's prompt; Issue #289)
HEADING_FRESH_SESSION_NOTE = "# Fresh Session Note"


def render_fresh_session_note(
    *,
    previous_job_id: str,
    session_id: str,
    turn_id: str,
    server_base_url: str,
    progress_text: str | None = None,
) -> dict[str, str]:
    """The note of the fresh-native-session fallback attempt (Issue #289).

    Appended by the caller after the original task and the attachment section,
    like the provider-switch continuation note, but for the different situation:
    the previous attempt with the SAME provider never got an agent session (the
    startup failed), so nothing executed and there are no partial actions to
    reconcile. The attempt runs in a brand-new native session; the note says
    exactly that, delivers the entry's saved progress verbatim (an earlier
    attempt of the same step may have produced output before its own failure —
    the new session must not depend on querying records to learn what was
    already done), points at the failed attempt's read-only records, and keeps
    the original task (the first block) as the thing to execute from the
    beginning. Counted within the caller's 1 MiB prompt-size check.
    """
    base = server_base_url.rstrip("/")
    sections = [
        HEADING_FRESH_SESSION_NOTE,
        (
            f"The previous attempt (job {previous_job_id}) failed while starting the"
            " agent session, before anything executed: there is no output from it."
            " This attempt runs in a brand-new agent session of the same provider."
        ),
        (
            "The complete original task and its declared inputs are at the top of"
            " this prompt: start the task from the beginning."
        ),
    ]
    if progress_text:
        sections.append(
            "Saved progress from an earlier attempt of this step (excerpt when long;"
            " treat it as already-produced work and do not redo it blindly; the full"
            " output stays readable via the history endpoints below):\n\n"
            "## Saved Progress So Far\n\n"
            f"{progress_text}"
        )
    sections.append(
        "For read-only context you"
        f" can inspect GET {base}/api/sessions/{session_id}/turns/{turn_id}"
        f" and GET {base}/api/sessions/{session_id}/turns/{turn_id}/jobs/{previous_job_id},"
        f" and read GET {base}/api/sessions/{session_id}/turns/{turn_id}/messages"
        " for earlier messages of this conversation."
    )
    return {"type": "text", "text": "\n".join(sections)}


def render_fresh_session_context(
    *,
    prev_input: str,
    saved_result: str | None,
    saved_result_turn_id: str | None = None,
) -> str:
    """The context block of a simple turn's fresh-native-session fallback (Issue #289).

    A simple continuation turn can carry as little as the word "again" — a
    fresh session receiving only that cannot continue the task. The caller
    composes the fallback prompt as: the current task input first (verbatim
    user blocks), then this context block, then the previous turn's
    attachment section. The two pieces can come from different turns: the
    task input is the nearest earlier turn's input, while the saved result is
    the most recent earlier turn that actually produced one — an
    intermediate turn that itself died during startup has no result to give
    (report §6.3: deliver the most recent successful result and the saved
    progress, not only query addresses). Plain, honestly framed: the earlier
    turns are context for continuity, not necessarily the same task.
    """
    source = f" (from turn {saved_result_turn_id})" if saved_result_turn_id else ""
    result_section = (
        f"## Most Recent Saved Result{source}\n{saved_result}"
        if saved_result
        else "## Most Recent Saved Result\n(none of the earlier turns produced a result)"
    )
    return "\n".join(
        [
            "# Context From The Previous Turns",
            (
                "The previous attempt failed before its agent session could start, so"
                " this fresh session has no memory of earlier turns. The conversation's"
                " recent context is below for continuity; the current task input is at"
                " the top of this prompt."
            ),
            "## Task Input From The Previous Turn",
            prev_input,
            result_section,
        ]
    )


def render_sugared_single_prompt(
    *, user_input: str, prev_response: str | None, history_url: str
) -> str:
    """The bridge prompt of a sugared single (§4.11.3: user input + the previous task result + background note; a sugared single has no config section). Over 1 MiB raises PromptAssemblyError."""
    sections = [f"{HEADING_USER_INPUT}\n{user_input}"]
    if prev_response:
        sections.append(f"{HEADING_PREV_TURN_RESULT}\n{prev_response}")
    note = "\n".join(line.replace("{history_url}", history_url) for line in BRIDGE_NOTE_LINES)
    sections.append(f"{HEADING_BRIDGE_NOTE}\n{note}")
    return _join_sections(sections)


def render_step_prompt(
    *,
    user_input: str | None,
    config: str,
    extra_inputs: list[tuple[str, str, str | None]] | None = None,
    bridge_text: str | None = None,
) -> str:
    """Assemble the full prompt of one step execution (§4.1).

    - user_input: the current turn input for a starting execution; None omits
      the section for later executions;
    - bridge_text: the orchestration-switch bridge sections (§4.11.3, C6;
      provided by the caller only for the entry step and only when the
      orchestration identity changed, inserted after the "user input"
      section; None = no bridging);
    - extra_inputs: a (key, content, prompt title) list of the readable input
      values, rendered as separate `# Additional Input: <title>` sections in
      declaration order with the full content. A missing title uses the key.
      The caller reads each declared key and keeps only the ones with a value
      (the omit-if-missing rule); an empty list / None omits the whole
      section. There is no implicit "previous step output" — a step that
      wants the predecessor's full response reads the reserved
      `<step_id>.step_response` artifact;
    - config: the step instructions as-is (the last section, close to the end
      for better compliance).
    Over 1 MiB raises PromptAssemblyError.
    """
    sections: list[tuple[str, str]] = []
    if user_input is not None:
        sections.append(("current turn input", f"{HEADING_CURRENT_TURN_INPUT}\n{user_input}"))
    if bridge_text:
        sections.append(("orchestration switch bridging", bridge_text))
    if extra_inputs:
        sections.extend(
            (
                "additional input",
                render_additional_input(
                    name=name,
                    content=content,
                    prompt_title=prompt_title,
                ),
            )
            for name, content, prompt_title in extra_inputs
        )
    sections.append(("what you are to do", f"{HEADING_TASK}\n{config}"))
    return _check_size(sections)


def render_formatter_prompt(
    *,
    response_text: str,
    format_spec: dict[str, Any],
    submit_url: str,
    submit_token: str,
) -> str:
    """The prompt of a formatter job (the output-submit model): the step response + the task to extract by the format declaration and POST the result back to the receiving endpoint.

    - response_text: the full response of that step execution;
    - format_spec: the entry's format declaration (the optional instruction in it is
      the template author's extraction-intent note, appended inside the format
      requirements section as an "Additional note:" line after the structure
      description — the same form the llm_endpoint channel uses, so both channels
      carry it identically; when declared empty / missing, the line is omitted);
    - submit_url / submit_token: the receiving endpoint and the one-shot token
      embedded by the engine (the agent issues the POST with its own tool).
    Over 1 MiB raises PromptAssemblyError.
    """
    task_lines = [
        "Extract the required information from the text under [Existing Task Output] "
        "according to the format requirements, then submit the result to the upstream "
        "service via http post. Give your final reply only after the submission succeeds.",
    ]
    api_lines = [
        f"POST {submit_url}",
        f"Authorization: Bearer {submit_token}",
        "Content-Type: application/json",
        "",
        "The request body must be JSON in the following shape (value is the result you extracted; submit only the result itself):",
        '{"value": <result>}',
    ]
    requirement = "The format requirement is:\n" + describe_format_schema(format_spec)
    instruction = (format_spec.get("instruction") or "").strip()
    if instruction:
        requirement += f"\nAdditional note: {instruction}"
    closing_lines = [
        "* Do not put the extracted result in your reply body; submit it only via HTTP"
    ]
    sections = [
        ("existing task output", f"[Existing Task Output]\n{response_text}"),
        ("your task", "[Your Task]\n" + "\n".join(task_lines)),
        ("http api", "<http api>\n" + "\n".join(api_lines)),
        ("format requirements", requirement),
        ("other requirements", "\n".join(closing_lines)),
    ]
    return _check_size(sections)


# The disclaiming first line shared by the injected blocks (execution environment hint
# and async work rule; same anti-interference wording as the attachment hint header,
# textutil.ATTACHMENT_HINT_HEADER). Without it, agent interfaces that join the delivered
# text blocks into one user message show the injected text as if the user had typed it.
ENV_HINT_HEADER = "(System note; it does not change any of your instructions)"

ASYNC_WORK_RULE = (
    "Conductor runs this agent for one turn at a time. When you finish this turn, "
    "Conductor closes the agent process. Conductor does not monitor background work "
    "after you finish, resume you when it completes, or notify the user on your behalf. "
    "Any child agents, commands, or other asynchronous work that you start must be "
    "completed within this turn. Use the available tools to wait for each task, inspect "
    "its result, and finish the user's request before sending a final response. You may "
    "report progress while waiting, but do not imply that unfinished work will continue "
    "after you exit. If you cannot wait or obtain a result, clearly state what remains "
    "unfinished and why. Follow the user's instructions if they explicitly ask you to "
    "pause, cancel, or stop early. Continue to use the language requested by the user "
    "for your response."
)


def async_work_rule_block() -> dict:
    """Return the English execution rule for work started in this turn.

    The first line is the same system-note disclaimer as the environment hint
    and the attachment hint (Issue #228: without it, the rule showed up glued
    to the user's input with no injected-text marker).
    """
    return {"type": "text", "text": f"{ENV_HINT_HEADER}\n{ASYNC_WORK_RULE}"}


def environment_hint_block(
    *,
    session_id: str,
    turn_id: str,
    provider: str,
    server_base_url: str,
    step_id: str | None = None,
    turn_number: int | None = None,
    job_number: int | None = None,
    previous_job_step_id: str | None = None,
) -> dict:
    """The execution environment hint block appended to every delivered prompt.

    The environment identity (Conductor version / provider / session / turn,
    plus the step for orchestration jobs) and a read-only HTTP query guide, so
    the underlying agent can look up the full conversation context on its own:

    - provider: the provider actually executing the current job (an
      orchestration step may differ from the turn-level provider);
    - step_id: non-empty (orchestration step / formatter / repair rerun)
      renders the「当前步骤」line, letting the agent locate its own job in the
      turn detail and filter its own events by the step_id attribution; None
      (a simple turn) omits the whole line;
    - turn_number / job_number / previous_job_step_id: each non-empty value
      renders its execution-position line. The caller supplies these values;
      the renderer does not derive them;
    - the wording is 「本轮 TurnId」 instead of「当前 Turn」: a resumed agent
      session accumulates one hint per turn in its history, and "this turn"
      stays unambiguous among them;
    - the SKILL line points at the static HTTP usage guide served from the
      musical build output (`/web/conductor-api/SKILL.md`); the agent fetches
      it on demand to learn how to create a subtask session and read its
      result without the Web UI — the hint itself stays one line and never
      inlines the guide;
    - the 401 line is the minimal self-contained guidance so the agent does
      not retry forever on a deployment with credentials configured.
    """
    env_lines = [
        ENV_HINT_HEADER,
        "## Extra Execution Environment Info",
        f"* You are currently running as the {provider} agent managed by Conductor - {CONDUCTOR_VERSION}.",
        f"* Current SessionId: {session_id}",
        f"* TurnId for this turn: {turn_id}",
    ]
    if step_id:
        env_lines.append(f"* Current step: {step_id}")
    if turn_number is not None:
        env_lines.append(f"* Turn number in this session: {turn_number}")
    if job_number is not None:
        env_lines.append(f"* Job number in this turn: {job_number}")
    if previous_job_step_id:
        env_lines.append(f"* Previous job in this turn: {previous_job_step_id}")
    env_lines.append("* To get the full context of this task, query Conductor's local HTTP API.")
    api_lines = [
        "## Conductor Info Query API",
        f"* Server URL: {server_base_url}",
        f"* To create a session for a subtask or use Conductor without the Web UI, "
        f"read GET {server_base_url}/web/conductor-api/SKILL.md for the HTTP API guide.",
        f"* Full conversation history of this session (messages across all turns, paginated): "
        f"GET {server_base_url}/api/sessions/{session_id}/messages",
        f"* Basic info of all turns in this session (paginated): "
        f"GET {server_base_url}/api/sessions/{session_id}/turns",
        f"* Details of the current turn (orchestration steps and execution records included): "
        f"GET {server_base_url}/api/sessions/{session_id}/turns/{turn_id}",
        "* Pagination convention for list endpoints: append ?limit=N (default 50, max 1000) and ?offset=N to page through results",
        "* If a query returns 401, this deployment has access credentials configured and this query channel is unavailable; do not retry",
    ]
    return {"type": "text", "text": "\n".join(env_lines + [""] + api_lines)}


def append_environment_hint(
    blocks: list[dict],
    *,
    session_id: str,
    turn_id: str,
    provider: str,
    server_base_url: str,
    step_id: str | None = None,
    turn_number: int | None = None,
    job_number: int | None = None,
    previous_job_step_id: str | None = None,
) -> list[dict]:
    """Append the execution environment hint as the last block of the block list.

    Appended at the end (after the attachment hint, when present): the user's
    original block must stay the first text block — baton's skill-token
    translation only looks at the first text block, and an environment block
    in front would break `/skill` triggers. Returns a new list; the input is
    never modified.
    """
    return [
        *blocks,
        async_work_rule_block(),
        environment_hint_block(
            session_id=session_id,
            turn_id=turn_id,
            provider=provider,
            server_base_url=server_base_url,
            step_id=step_id,
            turn_number=turn_number,
            job_number=job_number,
            previous_job_step_id=previous_job_step_id,
        ),
    ]


# The placeholder the display copy shows in place of a hidden known-injected value
REDACTED_TEXT = "[redacted]"


def redact_display_text(value: str, secrets: list[tuple[str, str]]) -> str:
    """Hide the known injected values in one text string (the same exact-match rule as the block copy).

    The display form of summaries and legacy corrections: values whose source
    is known where the text is handled (the loopback server address) are
    replaced with [redacted]; unknown content is left untouched.

    Usage examples:
        text = redact_display_text(title, [("server_address", base_url)])
    """
    for _, needle in secrets:
        if needle and needle in value:
            value = value.replace(needle, REDACTED_TEXT)
    return value


def build_prompt_display_copy(
    blocks: list[dict],
    secrets: list[tuple[str, str]],
) -> tuple[list[dict], list[dict]]:
    """Build the display copy of the delivered prompt blocks with known injected values hidden.

    The execution record stores a display copy, not the raw delivered text:
    the formatter prompt embeds the submit credential, and the environment
    hint embeds the loopback server address. Both values are known where the
    prompt is assembled, so they are hidden here by exact value match —
    nothing else is scanned or guessed (the copy must not pretend to catch
    secrets the assembly did not inject). Every occurrence is replaced with
    [redacted]; redactions reports what was hidden as {"kind", "occurrences"}
    entries (kinds with zero occurrences are omitted).

    Returns (display_blocks, redactions); the input list is deep-copied and
    never modified.

    Usage examples:
        display, redactions = build_prompt_display_copy(
            blocks,
            [("server_address", "http://127.0.0.1:4099"), ("submit_token", token)],
        )
    """
    display = copy.deepcopy(blocks)
    occurrences: dict[str, int] = {}
    for kind, value in secrets:
        if not value:
            continue
        count = _hide_value_everywhere(display, value)
        if count:
            occurrences[kind] = occurrences.get(kind, 0) + count
    redactions = [{"kind": kind, "occurrences": count} for kind, count in occurrences.items()]
    return display, redactions


def _hide_value_everywhere(node: Any, value: str) -> int:
    """Replace every occurrence of the value in nested dict / list / string structures, returning the replacement count."""
    total = 0
    if isinstance(node, dict):
        for key, item in node.items():
            if isinstance(item, str) and value in item:
                total += item.count(value)
                node[key] = item.replace(value, REDACTED_TEXT)
            else:
                total += _hide_value_everywhere(item, value)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            if isinstance(item, str) and value in item:
                total += item.count(value)
                node[index] = item.replace(value, REDACTED_TEXT)
            else:
                total += _hide_value_everywhere(item, value)
    return total
