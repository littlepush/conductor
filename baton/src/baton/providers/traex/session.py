"""TraeX ACP provider with model-dependent setting application.

TraeX refreshes ``configOptions`` after the model changes. The generic ACP
provider deliberately keeps its established order and behavior; this adapter
opens a plain ACP session first, then applies TraeX settings in the required
order: model, thought level, and agent mode.
"""

from __future__ import annotations

from baton.catalog import ProviderEntry
from baton.providers.acp.rpc import RpcError
from baton.providers.acp.session import AcpProvider, AcpSession
from baton.providers.base import Binding
from baton.providers.no_response import NoResponsePolicy


class TraexProvider(AcpProvider):
    """TraeX-specific ACP provider."""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        super().__init__(
            entry,
            decline_mode_switch=decline_mode_switch,
            no_response=no_response,
        )

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> AcpSession:
        """Open a TraeX ACP session and apply model-dependent settings."""
        session = await super().open_session(
            workdir,
            binding,
            agent=None,
            thought_level=None,
            model=None,
            human_request_wait=human_request_wait,
        )
        try:
            if model:
                self.current_phase = "model"
                await _apply_model_and_refresh(session, model)
            if thought_level:
                self.current_phase = "thought_level"
                await session.apply_thought_level(thought_level)
            if agent:
                self.current_phase = "agent_mode"
                await session.apply_agent_selection(agent)
            self.current_phase = None
        except BaseException:
            await session.close()
            raise
        return session


async def _apply_model_and_refresh(session: AcpSession, model: str) -> None:
    """Apply a TraeX model and retain returned model-dependent capabilities."""
    result = getattr(session, "_establish_result", None)
    config_options = result.get("configOptions") if isinstance(result, dict) else None
    group = _config_group(config_options, "model")
    options = group.get("options") if group is not None else None
    config_id = str(group.get("id", "")) if group is not None else ""
    if not isinstance(options, list) or not options or not config_id:
        if group is None:
            session.model_apply_error = (
                "model_apply_failed: the provider declares no model option, "
                f"so the model cannot be set: {model}"
            )
        else:
            session.model_apply_error = (
                "model_apply_failed: the model option has an unexpected shape "
                f"(missing id or options), so the model cannot be set: {model}"
            )
        return

    values = [
        str(item.get("value"))
        for item in options
        if isinstance(item, dict) and item.get("value") is not None
    ]
    values_text = ", ".join(values)
    if model not in values:
        session.model_apply_error = (
            f"model_apply_failed: the model {model} is not in the list of available "
            f"models (available: {values_text})"
        )
        return

    try:
        response = await session._rpc.request(  # noqa: SLF001 - TraeX adapter owns ordering
            "session/set_config_option",
            {"sessionId": session.agent_session_id, "configId": config_id, "value": model},
        )
    except RpcError as exc:
        session.model_apply_error = (
            f"model_apply_failed: the agent rejected the setting ({exc}); "
            f"available models: {values_text}"
        )
        return

    refreshed = response.get("configOptions") if isinstance(response, dict) else None
    if isinstance(refreshed, list) and isinstance(result, dict):
        session._establish_result = {  # noqa: SLF001 - TraeX capability refresh
            **result,
            "configOptions": refreshed,
        }


def _config_group(config_options: object, category: str) -> dict | None:
    """Return the first config option group for a category."""
    if not isinstance(config_options, list):
        return None
    return next(
        (
            item
            for item in config_options
            if isinstance(item, dict) and item.get("category") == category
        ),
        None,
    )
