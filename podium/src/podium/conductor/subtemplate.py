"""The sub-template step: a saved template referenced by name and embedded into the task snapshot.

A parent template declares a step of type ``sub_template`` with a
``template_ref`` (the name of a saved template) and an ``inputs`` mapping from
the referenced template's declared input names to the parent's artifact keys.
When a task is accepted (direct publish or enqueue), every name reference is
resolved into a full ``template`` object embedded inside the step; nested
references are resolved the same way, so the execution snapshot never jumps
across templates by name. Editing or deleting the referenced template later
does not affect accepted tasks or their continuations.

At execution time each entry into a sub-template step is one call. The call
gets a namespace derived from the parent step id and the entry ordinal; the
referenced template's body is rewritten with that namespace (every step id and
artifact key prefixed), so internal jobs, activations, transitions and
artifacts cannot collide with the parent flow, with other calls, or with the
same body running in another session. Agent conversation slots are derived
from the namespaced step id (hashed to fit the slot naming rule), so steps of
one call continue their own histories while the next item starts fresh ones.

Usage examples:
    expanded = expand_template_refs(body, loader)  # loader(name) -> body | None
    rewritten, return_id = rewrite_sub_template(child, "process_item#1")
    owner_template, step = resolve_step(template, "process_item#1#coding")
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.conductor.templates import END_LITERAL, built_in_signal_names
from podium.deep_json import clone_deep

# The step type of a sub-template call in a parent template
SUB_TEMPLATE_TYPE = "sub_template"
# The separator of runtime namespaces. It appears in no legal step id or
# artifact entry name, so a prefixed name can never collide with a declared one.
SUB_NS_SEP = "#"
# The base name of the synthetic step that completes the parent step when the
# call's internal flow reaches its successful ending
SUB_RETURN_BASE = "return"
# Bare signal names of routing conditions that are not artifact entry names
# (the built-in booleans the engine writes for the engine-evaluated step
# types); never prefixed. Sourced from templates.built_in_signal_names — the
# same vocabulary step_signal_map answers validation from — so a new built-in
# step type cannot leave this skip-list stale again (Issue #285: auto_reply
# was missing here and every auto_reply step inside a sub-template failed
# its turn with no_transition).
BARE_SIGNALS = built_in_signal_names()


class TemplateRefMissing(Exception):
    """A name reference cannot be resolved while accepting a task (the referenced template does not exist)."""


def is_namespaced_step(step_id: str) -> bool:
    """Whether a step id belongs to a sub-template call (runtime namespacing)."""
    return SUB_NS_SEP in step_id


def namespaced(namespace: str, name: str) -> str:
    """The namespaced form of a step id or artifact key inside one call."""
    return f"{namespace}{SUB_NS_SEP}{name}"


def sub_template_steps(body: dict) -> list[tuple[str, dict]]:
    """The (step id, step) pairs of a body that declare a sub-template step.

    Malformed bodies (a non-object steps field) carry none — the write-time
    validation reports the shape, this reader only collects.
    """
    steps = body.get("steps") if isinstance(body, dict) else None
    if not isinstance(steps, dict):
        return []
    result: list[tuple[str, dict]] = []
    for step_id, step in steps.items():
        if isinstance(step, dict) and step.get("type") == SUB_TEMPLATE_TYPE:
            result.append((str(step_id), step))
    return result


def has_name_references(body: dict) -> bool:
    """Whether the body still carries sub-template steps without an embedded copy."""
    return any(not isinstance(step.get("template"), dict) for _, step in sub_template_steps(body))


# ---- task snapshot expansion (accept time) ----


def expand_template_refs(
    body: dict, loader: Callable[[str], dict | None], _path: tuple[str, ...] = ()
) -> dict:
    """Resolve every ``template_ref`` into an embedded ``template`` object (recursively).

    Steps that already carry an embedded copy stay untouched (a frozen
    snapshot being re-published). Raises TemplateRefMissing when a referenced
    template does not exist; a reference chain that loops is reported the same
    way (stored templates are cycle-free by validation, so this is defense).
    """
    result = clone_deep(body)
    pending: list[tuple[dict, tuple[str, ...]]] = [(result, _path)]
    while pending:
        current, path = pending.pop()
        steps = current.get("steps")
        if not isinstance(steps, dict):
            continue
        for step_id, step in steps.items():
            if not isinstance(step, dict) or step.get("type") != SUB_TEMPLATE_TYPE:
                continue
            embedded = step.get("template")
            if isinstance(embedded, dict):
                continue
            ref = step.get("template_ref")
            if not isinstance(ref, str) or not ref:
                raise TemplateRefMissing(
                    f"step {step_id}: the sub-template step has no template_ref name"
                )
            if ref in path:
                raise TemplateRefMissing(
                    f"step {step_id}: the template references form a cycle ({' -> '.join((*path, ref))})"
                )
            child = loader(ref)
            if child is None:
                raise TemplateRefMissing(
                    f"step {step_id}: the referenced template {ref!r} does not exist"
                )
            embedded = clone_deep(child)
            step["template"] = embedded
            pending.append((embedded, (*path, ref)))
    return result


# ---- write-time reference analysis (validation support) ----


def find_reference_cycle(
    body: dict, root_name: str, loader: Callable[[str], dict | None]
) -> list[str] | None:
    """The reference chain from the body back to a repeated name (a cycle), or None.

    The root name counts as visited: a chain that walks back to the template
    being validated is a cycle no matter what the stored bodies look like.
    Unresolvable references stop the walk (dangling references are allowed at
    write time; accepting a task with them fails instead).
    """

    pending: list[tuple[dict, tuple[str, ...]]] = [(body, (root_name,))]
    while pending:
        current, path = pending.pop()
        for _step_id, step in sub_template_steps(current):
            if isinstance(step.get("template"), dict):
                continue
            ref = step.get("template_ref")
            if not isinstance(ref, str) or not ref:
                continue
            if ref in path:
                return [*path, ref]
            child = loader(ref)
            if child is not None:
                pending.append((child, (*path, ref)))
    return None


def expansion_totals(
    body: dict, loader: Callable[[str], dict | None], _path: tuple[str, ...] = ()
) -> tuple[int, int]:
    """The (step count, routing rule count) of the fully expanded template.

    Every reference counts its embedded copy once per occurrence. A reference
    that cannot be resolved stops that branch (dangling references are allowed
    at write time), so the totals are a lower bound in that case.
    """
    total_steps = 0
    total_rules = 0
    pending: list[tuple[dict, tuple[str, ...]]] = [(body, _path)]
    while pending:
        current, path = pending.pop()
        steps = current.get("steps") or {}
        if not isinstance(steps, dict):
            continue
        for step in steps.values():
            total_steps += 1
            if not isinstance(step, dict):
                continue
            routing = step.get("routing")
            if isinstance(routing, list):
                total_rules += len(routing)
            if step.get("type") != SUB_TEMPLATE_TYPE or isinstance(step.get("template"), dict):
                continue
            ref = step.get("template_ref")
            child = loader(ref) if isinstance(ref, str) else None
            if child is not None and ref not in path:
                pending.append((child, (*path, str(ref))))
    return total_steps, total_rules


def declared_input_names(body: dict) -> set[str]:
    """The input names a template declares for its callers to provide."""
    inputs = body.get("inputs")
    if not isinstance(inputs, list):
        return set()
    return {name for name in inputs if isinstance(name, str) and name}


# ---- runtime rewriting (one call) ----


def _rewrite_artifact_key(key: Any, prefix: str, preserve_original_requirement: bool) -> Any:
    if not isinstance(key, str):
        return key
    if preserve_original_requirement and key == ORIGINAL_REQUIREMENT_ARTIFACT:
        return key
    return prefix + key


def _preserves_original_requirement(body: dict) -> bool:
    local_artifact_names = declared_input_names(body)
    for step in (body.get("steps") or {}).values():
        if not isinstance(step, dict):
            continue
        for output in step.get("outputs") or []:
            if isinstance(output, dict) and isinstance(output.get("name"), str):
                local_artifact_names.add(output["name"])
    return ORIGINAL_REQUIREMENT_ARTIFACT not in local_artifact_names


def _rewrite_key_list(keys: Any, prefix: str, preserve_original_requirement: bool) -> Any:
    if not isinstance(keys, list):
        return keys
    return [_rewrite_artifact_key(key, prefix, preserve_original_requirement) for key in keys]


def _rewrite_when(when: Any, prefix: str, preserve_original_requirement: bool) -> Any:
    if not isinstance(when, list):
        return when
    rewritten = []
    for atom in when:
        if (
            isinstance(atom, dict)
            and isinstance(atom.get("output"), str)
            and atom["output"] not in BARE_SIGNALS
        ):
            atom = {
                **atom,
                "output": _rewrite_artifact_key(
                    atom["output"], prefix, preserve_original_requirement
                ),
            }
        rewritten.append(atom)
    return rewritten


def _rewrite_to(to: Any, prefix: str, return_id: str) -> Any:
    if to == END_LITERAL:
        return return_id
    if isinstance(to, str):
        return prefix + to
    if isinstance(to, list):
        return [
            return_id if item == END_LITERAL else prefix + item if isinstance(item, str) else item
            for item in to
        ]
    return to


def _rewrite_step(step: dict, prefix: str, preserve_original_requirement: bool) -> dict:
    """Rewrite one child step: its artifact keys and step references get the prefix.

    The embedded ``template`` object of a nested sub-template step stays
    verbatim — it is rewritten with its own namespace when its own call runs.
    """
    step = clone_deep(step)
    if isinstance(step.get("extra_inputs"), list):
        extra_inputs = step["extra_inputs"]
        configured_titles = step.get("extra_input_titles")
        rewritten_titles = (
            {
                _rewrite_artifact_key(key, prefix, preserve_original_requirement): value
                for key, value in configured_titles.items()
            }
            if isinstance(configured_titles, dict)
            else {}
        )
        for key in extra_inputs:
            if isinstance(key, str) and key:
                rewritten_titles.setdefault(
                    _rewrite_artifact_key(key, prefix, preserve_original_requirement), key
                )
        step["extra_input_titles"] = rewritten_titles
        step["extra_inputs"] = _rewrite_key_list(
            extra_inputs, prefix, preserve_original_requirement
        )
    if isinstance(step.get("items"), str) and step["items"]:
        step["items"] = _rewrite_artifact_key(step["items"], prefix, preserve_original_requirement)
    if isinstance(step.get("watch"), str) and step["watch"]:
        step["watch"] = _rewrite_artifact_key(step["watch"], prefix, preserve_original_requirement)
    outputs = step.get("outputs")
    if isinstance(outputs, list):
        for entry in outputs:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"]:
                entry["name"] = prefix + entry["name"]
    if step.get("type") == SUB_TEMPLATE_TYPE and isinstance(step.get("inputs"), dict):
        step["inputs"] = {
            key: _rewrite_artifact_key(value, prefix, preserve_original_requirement)
            if isinstance(value, str) and value
            else value
            for key, value in step["inputs"].items()
        }
    routing = step.get("routing")
    if isinstance(routing, list):
        for rule in routing:
            if not isinstance(rule, dict):
                continue
            if "when" in rule:
                rule["when"] = _rewrite_when(rule["when"], prefix, preserve_original_requirement)
    return step


def rewrite_sub_template(child: dict, namespace: str) -> tuple[dict, str]:
    """Rewrite the referenced template for one call.

    Every step id, artifact key and routing target of the child body is
    prefixed with the call namespace, so the rewritten body runs through the
    ordinary engine machinery with no awareness of nesting. The child's
    successful endings (``to: "end"`` rules and table-less terminal steps) are
    redirected to a synthetic return step; the engine completes the parent
    step when that step runs. Returns (rewritten template, return step id).
    """
    prefix = namespaced(namespace, "")
    child = clone_deep(child)
    raw_steps = child.get("steps") or {}
    preserve_original_requirement = _preserves_original_requirement(child)
    base = SUB_RETURN_BASE
    while base in raw_steps:
        base = f"{base}_x"
    return_id = prefix + base
    steps: dict[str, Any] = {}
    for step_id, step in raw_steps.items():
        if isinstance(step, dict):
            steps[prefix + str(step_id)] = _rewrite_step(
                step, prefix, preserve_original_requirement
            )
        else:
            steps[prefix + str(step_id)] = step
    # The successful endings of the call: to:"end" rules route to the return
    # step; a table-less terminal step gets a synthetic always-rule doing the
    # same. The to targets are rewritten in this single pass (the per-step
    # rewrite leaves them alone so the end marker survives until here).
    for step in steps.values():
        if not isinstance(step, dict):
            continue
        routing = step.get("routing")
        if not isinstance(routing, list) or not routing:
            step["routing"] = [{"when": True, "to": return_id}]
            continue
        for rule in routing:
            if not isinstance(rule, dict):
                continue
            rule["to"] = _rewrite_to(rule.get("to"), prefix, return_id)
    rewritten = dict(child)
    rewritten["steps"] = steps
    entry = child.get("entry")
    if isinstance(entry, str) and entry:
        rewritten["entry"] = prefix + entry
    final_response = child.get("final_response")
    if (
        isinstance(final_response, dict)
        and isinstance(final_response.get("artifact"), str)
        and final_response["artifact"]
    ):
        rewritten["final_response"] = {
            "artifact": _rewrite_artifact_key(
                final_response["artifact"], prefix, preserve_original_requirement
            )
        }
    return rewritten, return_id


# ---- namespaced step resolution (resume support) ----


def resolve_step(template: dict, step_id: str) -> tuple[dict | None, dict | None]:
    """Resolve a possibly namespaced step id against a template snapshot.

    A namespaced id walks the embedded copies (``a#1#b#2#c`` = call 1 on root
    step ``a``, inside it call 2 on child step ``b``, inside that step ``c``).
    Returns (owner template body, step definition); either is None when the id
    does not resolve (an unknown step, a plain id absent from the body, or a
    malformed namespace path).
    """
    current: dict | None = template
    if SUB_NS_SEP not in step_id:
        step = (current.get("steps") or {}).get(step_id) if isinstance(current, dict) else None
        return current, step if isinstance(step, dict) else None
    parts = step_id.split(SUB_NS_SEP)
    # A step id alternates name / ordinal / name / ... / name, so it has an odd
    # number of segments; an even count is a call namespace, not a step id
    if len(parts) % 2 == 0:
        return current, None
    for index in range(0, len(parts) - 2, 2):
        if not isinstance(current, dict):
            return None, None
        step = (current.get("steps") or {}).get(parts[index])
        if not isinstance(step, dict) or step.get("type") != SUB_TEMPLATE_TYPE:
            return current, None
        child = step.get("template")
        if not isinstance(child, dict):
            return current, None
        current = child
    if not isinstance(current, dict):
        return None, None
    step = (current.get("steps") or {}).get(parts[-1])
    return current, step if isinstance(step, dict) else None


def resolve_runtime_step(template: dict, step_id: str) -> tuple[dict | None, dict | None]:
    """Resolve a step and apply the artifact-key rewrite used by its sub-template call.

    Plain top-level steps are returned unchanged. A namespaced child step is
    copied and rewritten with its complete call namespace so API operations
    address the same output artifacts as the orchestration engine.
    """
    owner, step = resolve_step(template, step_id)
    if step is None or SUB_NS_SEP not in step_id:
        return owner, step
    namespace = step_id.rsplit(SUB_NS_SEP, 1)[0]
    return owner, _rewrite_step(
        step,
        namespaced(namespace, ""),
        _preserves_original_requirement(owner or {}),
    )


def parse_step_path(step_id: str) -> list[str] | None:
    """Split a namespaced step id into its segments, or None when malformed.

    The segments alternate step name / call ordinal / step name / ...; every
    ordinal segment must be digits and every name segment must be non-empty.
    Returns None for plain ids without a namespace and for malformed paths.
    """
    if SUB_NS_SEP not in step_id:
        return None
    parts = step_id.split(SUB_NS_SEP)
    if len(parts) % 2 == 0:
        return None
    for index, part in enumerate(parts):
        if index % 2 == 0:
            if not part:
                return None
        elif not part.isdigit():
            return None
    return parts


def conversation_activation(step_id: str, step: dict, mode: str | None = None) -> dict[str, str]:
    """Describe the target's history selection for an activation write.

    Example: ``conversation_activation("work", {"type": "sub_template"}, "new")``.
    Legacy per-item agent settings apply only without an explicit transition policy.
    """
    kind = step.get("type", "agent")
    if kind not in ("agent", SUB_TEMPLATE_TYPE):
        return {}
    if kind == "agent" and step.get("conversation_scope") == "item" and mode is None:
        return {}
    scope = step.get("_history_scope")
    address = f"{scope}#{step_id.rsplit('#', 1)[-1]}" if scope else step_id
    default = (
        step_id
        if not scope and kind == "agent"
        else "sub_" + hashlib.blake2s(address.encode(), digest_size=12).hexdigest()
    )
    return {
        "history_key": f"{kind}:{address}",
        "conversation_default": default,
        "conversation_mode": mode or "reuse",
    }
