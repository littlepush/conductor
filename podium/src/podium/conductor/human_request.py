"""The handling semantics of agent human requests (dimension one: requests an agent initiates mid-run that need a human answer).

After baton receives a reverse request from the agent (an authorization or a
question), it always suspends and reports a `human_request` event, waiting for
podium to deliver the decision command (protocol doc §3 / §7.1). This module is
the concentrated place of the podium-side semantics:

- the values and the default of the step-level `on_human_request` attribute;
- the reply rule of a terminate close — the question text always reaches the user;
- the rules of a pause wait — the wait kind mark, the answer validation, and the
  resend registration (a resent request after a disconnect-and-reconnect does
  not re-enter the wait; there is deliberately no question count cap — an
  agent talking to a human is the normal case, not a resource to ration);
- the decision value of a human request `stop_reason=human_request` (written into the jobs / turns rows).

Template attributes are not passed to baton; the decision points are
concentrated in podium (baton only reports and executes decisions). Dimension
two (the continuation mode after an abnormal ending) belongs to another phase
and is not in this module.
"""

from __future__ import annotations

# The two values of the step-level on_human_request attribute
ON_HUMAN_REQUEST_TERMINATE = "terminate"
ON_HUMAN_REQUEST_PAUSE = "pause"
# Default: pause — an agent question mid-step suspends the job and waits for a human
# answer, the turn continues from where it paused (step-level timeout_seconds still
# applies). The old default terminate ended the whole orchestration on the first
# question while showing completed (Issue #91), and template authors rarely declare
# the attribute at all, so the safe behavior has to be the default. Simple turns have
# been on pause since Issue #51; the two defaults are now the same value, but the
# constants stay separate because the two paths reach it differently.
DEFAULT_ON_HUMAN_REQUEST = ON_HUMAN_REQUEST_PAUSE
# A no-template turn (a simple direct conversation) always handles a human request as
# pause: the agent stays alive waiting for the human answer (the existing pause path
# covers restart / cancel).
SIMPLE_TURN_ON_HUMAN_REQUEST = ON_HUMAN_REQUEST_PAUSE
# The two supported values (the static validation admits against this set)
SUPPORTED_ON_HUMAN_REQUEST_MODES = (ON_HUMAN_REQUEST_TERMINATE, ON_HUMAN_REQUEST_PAUSE)

# The three actions of the decision command (the human_request_resolve command of protocol doc §3)
ACTION_TERMINATE = ON_HUMAN_REQUEST_TERMINATE
ACTION_ANSWER = "answer"
# Decline the request (no answer given): baton replies with the provider's decline
# form (protocol doc §7.1.3) — the only path to reject e.g. a plan approval that
# offers a single "Approve" option. choice / text are always empty for a decline
# (none of the decline forms carries free text).
ACTION_DECLINE = "decline"

# Wait kinds (the jobs.wait_kind column): the basis for distinguishing the two
# kinds of waits, and also the basis for judging "can the wait survive a restart"
# during recovery
WAIT_KIND_DECLARED = "declared"  # the wait of a template-declared human step (no process)
WAIT_KIND_AGENT_QUESTION = "agent_question"  # an agent-requested pause (has a process)

# Wait phases of a declared wait (the phase field of waiting_request_json): a
# human step that declares input_prompts waits twice in the SAME job — first for
# a verdict (choice), then for the follow-up free text (input) when the picked
# value is a key in input_prompts. A single-phase human step carries no phase field
# (a missing field reads as single-phase, the same convention as wait_kind).
WAIT_PHASE_CHOICE = "choice"
WAIT_PHASE_INPUT = "input"

# The decision value of a human-request close: the stop_reason written into the jobs / turns rows
# (the enum of the stop_reason the agent reports itself is unchanged; the two are different sources)
HUMAN_REQUEST_STOP_REASON = "human_request"

# The fixed fallback explanation used when an event has neither a title nor a body (guaranteeing the user sees at least one explanation)
HUMAN_REQUEST_FALLBACK_TEXT = "The agent asked for human confirmation but gave no question text."


def resolve_on_human_request(step: dict) -> str:
    """The human-request handling mode declared by the step (default pause)."""
    mode = step.get("on_human_request")
    if isinstance(mode, str) and mode:
        return mode
    return DEFAULT_ON_HUMAN_REQUEST


def compose_question_text(title: str, description: str) -> str:
    """Compose the question text: the title and the body each take one line (an empty part is omitted)."""
    parts = [part.strip() for part in (title, description) if isinstance(part, str)]
    return "\n".join(part for part in parts if part)


def contains_question(text: str, title: str, description: str) -> bool:
    """Whether the text contains the question text (containing either the title or the body counts)."""
    for part in (description, title):
        piece = part.strip() if isinstance(part, str) else ""
        if piece and piece in text:
            return True
    return False


def question_reply(assistant_text: str | None, title: str, description: str) -> str:
    """The reply text of a human-request close (the question text always reaches the user).

    Prefer the agent's own final reply (when it contains the question, the
    question is already spelled out there); when the agent did not write it or
    did not put the question into the reply (observed in practice: some agents
    just write one line like "permission denied" after receiving the terminate
    error code), compose it from the title and body in the event — the event
    has the full question text and does not depend on agent cooperation. When
    the event has neither a title nor a body, use the fixed fallback
    explanation (no empty reply is left).
    """
    if assistant_text and contains_question(assistant_text, title, description):
        return assistant_text
    composed = compose_question_text(title, description)
    return composed or HUMAN_REQUEST_FALLBACK_TEXT


def waiting_request_payload(
    *,
    request_id: str,
    kind: str,
    title: str,
    description: str,
    options: list[str],
    questions: list[dict] | None = None,
) -> dict:
    """The original text of a waiting human request (written into the jobs.waiting_request_json column).

    request_id is the request identifier on the baton side: when answering, the
    answer is sent back to that suspended request by it; it is not exposed
    externally (see waiting_request_view). questions is the per-question list of
    a multi-question request (each entry {header, question, options}; protocol
    doc §5.2): kept as-is when present so the answer validation and the client
    rendering can work per question; absent for single-question requests (the
    legacy four fields carry the whole request).
    """
    payload = {
        "request_id": request_id,
        "kind": kind,
        "title": title,
        "description": description,
        "options": list(options),
    }
    if questions:
        payload["questions"] = [dict(question) for question in questions]
    return payload


def event_questions(data: dict) -> list[dict] | None:
    """The per-question list of a multi-question human_request event (or None).

    Only well-formed entries pass through (a question text and an options list):
    baton guarantees the shape (protocol doc §5.2), the strip here is a guard
    against a misbehaving producer so the wait never enters with unusable
    questions (an unanswerable group would hang the submit validation). The
    per-question multiSelect flag and option_details (option descriptions,
    Issue #102) ride along as optional keys so the client can render
    multi-select and option descriptions; entries without them keep the plain
    three-field shape.
    """
    raw = data.get("questions")
    if not isinstance(raw, list):
        return None
    questions: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("question") or "").strip()
        raw_options = item.get("options")
        options = [str(o) for o in raw_options] if isinstance(raw_options, list) else []
        if not text or not options:
            continue
        entry: dict = {
            "header": str(item.get("header") or ""),
            "question": text,
            "options": options,
        }
        if item.get("multiSelect") is True:
            entry["multiSelect"] = True
        details = item.get("option_details")
        if isinstance(details, list):
            cleaned = [
                {
                    "label": str(detail.get("label") or ""),
                    "description": str(detail.get("description") or ""),
                }
                for detail in details
                if isinstance(detail, dict) and str(detail.get("label") or "")
            ]
            if cleaned:
                entry["option_details"] = cleaned
        questions.append(entry)
    return questions or None


def first_enum_entry(step: dict) -> dict | None:
    """The first enum output entry of a human step (the entry the banner options, the submit write, and default_value all use); None when absent."""
    for entry in step.get("outputs") or []:
        if isinstance(entry, dict) and isinstance(entry.get("format"), dict):
            fmt = entry["format"]
            if fmt.get("type") == "enum" and isinstance(fmt.get("values"), list):
                return entry
    return None


def step_input_prompts(step: dict) -> dict[str, str]:
    """Return the per-verdict follow-up prompts of a human step.

    The legacy input_values/input_config pair remains readable until persisted
    templates have passed through the one-shot migration.
    """
    prompts = step.get("input_prompts")
    if isinstance(prompts, dict):
        return {
            key: value
            for key, value in prompts.items()
            if isinstance(key, str) and isinstance(value, str)
        }
    values = step.get("input_values")
    prompt = step.get("input_config")
    if not isinstance(values, list) or not isinstance(prompt, str):
        return {}
    return {value: prompt for value in values if isinstance(value, str)}


def step_input_values(step: dict) -> list[str]:
    """Return verdict values that require a follow-up input."""
    prompts = step_input_prompts(step)
    if prompts:
        return list(prompts)
    values = step.get("input_values")
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str)]


def declared_waiting_request(step: dict, inputs: list[tuple[str, str]] | None = None) -> dict:
    """The waiting_request payload of a declared wait (a template-declared human step).

    With no baton process and no request event, the request text is composed
    from the step config:

    - title takes the step config summary (the explanation text of a human step, like "state your request");
    - when an enum output entry is declared, options takes its enum values and
      kind = "verdict" (the client renders the verdict options accordingly);
      without one, options is empty and kind = "input" (a plain free-text submit);
    - inputs is the banner's input snapshot ((key, value) pairs read
      non-consuming at wait entry — the engine takes the snapshot so a parallel
      branch writing the same key cannot change what the confirming human
      sees); the client renders one block per key below the title;
    - a step declaring input_prompts (the two-phase form) additionally carries
      phase = "choice" — the verdict submit then switches the same job's wait
      to the follow-up text phase (declared_followup_input_request) instead of
      completing it;
    - request_id stays an empty string — a declared wait has no baton-side
      request identifier, and it is not exposed externally either (see
      waiting_request_view).
    """
    enum_entry = first_enum_entry(step)
    options = [str(v) for v in enum_entry["format"]["values"]] if enum_entry else []
    title = str(step.get("config") or "").strip()
    payload = waiting_request_payload(
        request_id="",
        kind="verdict" if options else "input",
        title=title,
        description="",
        options=options,
    )
    if options and step_input_values(step):
        payload["phase"] = WAIT_PHASE_CHOICE
    if inputs:
        titles = step.get("extra_input_titles")
        payload_inputs: list[dict] = []
        for name, content in inputs:
            item = {"name": str(name), "content": str(content)}
            prompt_title = titles.get(name) if isinstance(titles, dict) else None
            if isinstance(prompt_title, str):
                item["prompt_title"] = prompt_title
            payload_inputs.append(item)
        payload["inputs"] = payload_inputs
    return payload


def declared_followup_input_request(
    step: dict, *, verdict: str, previous_inputs: list[dict] | None
) -> dict:
    """The waiting_request payload of the follow-up text phase (the second wait of a two-phase human step).

    The verdict submit picked an input_prompts member, so the same job keeps
    waiting — now for free text. The payload:

    - kind = "input" with empty options: the client switches to the free-text
      form (the composer takeover of a declared input wait) with no code change;
    - title takes the prompt assigned to the selected verdict;
    - inputs reuses the snapshot stored in the phase-1 payload verbatim plus one
      appended block for the picked verdict — the phase-1 snapshot read was
      consuming for once entries, so re-reading artifacts here would break the
      delivery rule; the stored copy is the only correct source;
    - verdict keeps the picked value for the submit endpoint (it completes the
      job and wakes the engine after the text lands);
    - phase = "input" marks the second wait (the submit endpoint accepts text
      only in this phase).
    """
    enum_entry = first_enum_entry(step)
    payload = waiting_request_payload(
        request_id="",
        kind="input",
        title=step_input_prompts(step).get(verdict, "").strip(),
        description="",
        options=[],
    )
    payload["phase"] = WAIT_PHASE_INPUT
    payload["verdict"] = str(verdict)
    blocks: list[dict] = []
    for item in previous_inputs or []:
        if isinstance(item, dict):
            block = {
                "name": str(item.get("name") or ""),
                "content": str(item.get("content") or ""),
            }
            prompt_title = item.get("prompt_title")
            if isinstance(prompt_title, str):
                block["prompt_title"] = prompt_title
            blocks.append(block)
    if enum_entry is not None:
        blocks.append({"name": str(enum_entry.get("name") or ""), "content": str(verdict)})
    if blocks:
        payload["inputs"] = blocks
    return payload


def waiting_request_view(payload: dict | None) -> dict | None:
    """The external presentation form of a waiting human request (the client renders the question UI from it).

    The fields kind / title / description / options, the optional declared-wait
    input snapshot inputs (one {name, content} per key), and the optional
    per-question list questions (multi-question requests; the client renders the
    grouped form from it). request_id is exposed so the client can bind the
    pending wait to the matching human_request record (Issue #226: an
    agent_question record only counts as waiting while the current wait carries
    its id); a declared wait has no baton-side id and the field is "".
    """
    if not isinstance(payload, dict):
        return None
    options = payload.get("options")
    view = {
        "request_id": str(payload.get("request_id") or ""),
        "kind": str(payload.get("kind") or ""),
        "title": str(payload.get("title") or ""),
        "description": str(payload.get("description") or ""),
        "options": [str(item) for item in options] if isinstance(options, list) else [],
    }
    # The wait phase of a two-phase human step (choice / input); single-phase
    # waits carry no phase and the field stays absent in the view
    phase = payload.get("phase")
    if isinstance(phase, str) and phase:
        view["phase"] = phase
    raw_inputs = payload.get("inputs")
    if isinstance(raw_inputs, list):
        inputs = []
        for item in raw_inputs:
            if not isinstance(item, dict):
                continue
            rendered = {
                "name": str(item.get("name") or ""),
                "content": str(item.get("content") or ""),
            }
            prompt_title = item.get("prompt_title")
            if isinstance(prompt_title, str):
                rendered["prompt_title"] = prompt_title
            inputs.append(rendered)
        if inputs:
            view["inputs"] = inputs
    questions = event_questions(payload)
    if questions:
        view["questions"] = questions
    return view


def choice_allowed(choice: str, options: list[str]) -> bool:
    """Whether an answer option belongs to the selectable range of the request (a validation failure when not)."""
    return choice in options


class SeenHumanRequests:
    """The registration of human requests already handled within one turn (resend protection only).

    Why a registration is still needed without a count cap: on a
    disconnect-and-reconnect, baton resends the same request event. The
    turn context only remembers the latest request, so a resend of an
    earlier (already answered) request cannot be told apart from a genuinely
    new one by the context alone — the per-turn registration closes that
    gap. Nothing is counted; a first sight returns True, a resend False.
    """

    def __init__(self) -> None:
        # (turn_id, job_id or "") -> the request identifiers already handled
        self._seen: dict[tuple[str, str], set[str]] = {}

    def mark_seen(self, *, turn_id: str, job_id: str | None, request_id: str) -> bool:
        """Register one human request -> whether this is its first arrival in this turn."""
        seen = self._seen.setdefault((turn_id, job_id or ""), set())
        if request_id in seen:
            return False
        seen.add(request_id)
        return True

    def forget_turn(self, turn_id: str) -> None:
        """Clear the registrations of one turn (called when the turn ends, to keep the records from growing forever)."""
        self._seen = {key: value for key, value in self._seen.items() if key[0] != turn_id}
