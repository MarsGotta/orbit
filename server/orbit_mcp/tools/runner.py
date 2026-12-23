"""How every tool call runs: the current configuration, the Mac it is about,
and every failure turned into a tool result."""

from __future__ import annotations

from collections.abc import Callable
from time import monotonic
from typing import Annotated

from mcp.types import CallToolResult, ImageContent, TextContent
from pydantic import Field

from orbit_hub.errors import HubError
from orbit_hub.log import bind_op

from ..config import Config, ConfigError
from ..devices import device_selection
from ..hub import HubClient, HubClientError
from ..refusals import error_result, unexpected_result

# The `device` argument of every tool that reaches a Mac.
MacName = Annotated[
    str | None,
    Field(
        description=(
            "The Mac to use, by its name in Orbit (orbit_devices lists them). "
            "Without it, the Mac the person is writing from."
        )
    ),
]


def text(value: str) -> TextContent:
    return TextContent(type="text", text=value)


def ok(*content: TextContent | ImageContent) -> CallToolResult:
    return CallToolResult(content=list(content), isError=False)


def page_start(value, name: str) -> int:
    """Where a paged answer starts: `after_index`, 0 when absent."""
    if value is None:
        return 0
    if type(value) is not int or not 0 <= value < 2**63:
        raise HubClientError(
            "invalid_parameters",
            detail={"refusal": {"code": "invalid_parameters", "parameter": name}},
        )
    return value


class ToolRunner:
    """What every tool shares: the hub, the configuration as last read, the clock."""

    def __init__(self, config: Config, hub_client: HubClient, clock: Callable[[], float]):
        self._config = config
        self.hub_client = hub_client
        self.clock = clock

    def current_config(self) -> Config:
        try:
            refreshed = self._config.reload_if_changed()
        except ConfigError:
            raise HubClientError("config_invalid") from None
        if refreshed is not self._config:
            self._config = refreshed
            self.hub_client.update_config(refreshed)
        return self._config

    async def invoke(self, operation, device=None, *, reaches_mac=False) -> CallToolResult:
        """Run one tool call. `device` is the Mac its call names (None: the
        Mac of the turn, `devices.device_selection`); `operation` may choose
        another identity, the one the hub says an action ran on. A tool that
        `reaches_mac` ends its result, refusals included, with the Mac it
        came from, so the agent's own history says which Mac answered."""
        started = monotonic()
        turn_bound = getattr(self.hub_client, "local_request", None) is not None
        if not turn_bound:
            bind_op(None)
        selection = None
        refused = None

        async def select(device_id: str | None = None):
            nonlocal selection
            config = self.current_config()
            selection = await device_selection(config, self.hub_client, device, device_id)
            return selection

        try:
            result = await operation(select)
        except HubClientError as exc:
            refused = exc.code
            result = error_result(exc, selection)
            if turn_bound:
                # The HTTP caller uses the same diagnostic fields as the MCP text renderer.
                refusal = exc.detail.get("refusal")
                result.structured_content = {
                    **(refusal if isinstance(refusal, dict) else {}),
                    **(result.structured_content or {}),
                    "code": exc.code,
                }
        except HubError:
            raise
        except Exception:  # noqa: BLE001 -- MCP must return every failure as a tool result
            selected = selection.requested_name if selection is not None else device
            result = unexpected_result(selected, started)
        if selection is not None and selection.notice is not None:
            result.content.append(text(selection.notice))
        # A Mac that is not connected answered nothing: its refusal names it.
        if reaches_mac and selection is not None and refused != "device_unavailable":
            result.content.append(text(selection.origin()))
        return result
