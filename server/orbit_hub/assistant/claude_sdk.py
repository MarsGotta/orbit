"""Claude turns through Anthropic's official Python Agent SDK and Claude CLI.

Only the SDK starts and talks to Claude. Orbit never opens account files or
implements Anthropic authentication. Each turn owns its SDK context; later
turns resume the same vendor session from the agent's configuration folder.
"""

import asyncio
import base64
import json
import logging
import os

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    CLIConnectionError,
    CLIJSONDecodeError,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    ProcessError,
    RateLimitEvent,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from claude_agent_sdk import TextBlock as SdkTextBlock

from ..genui import TURN_ENV
from ..genui.turn import current_grant
from .agent_config import instructions_text
from .backend import (
    ActivityItem,
    ImageBlock,
    MessageChunk,
    MessageComplete,
    StatusNotice,
    TextBlock,
)
from .claude_transport import ConfiguredTransport
from .deletion import command_deletion
from .official_tools import MAX_AGENT_MESSAGE_BYTES, OPEN_TIMEOUT_SECONDS, VendorProcess
from .orbit_context import current_orbit_instructions
from .tool_availability import launch_failure

# Pinned Claude Code 2.1.310 preset: local reads and searches, and the
# session's own bookkeeping (its to-do list, its tasks and subagents), which
# changes nothing outside it. Unknown tools, including future additions,
# require a card. The hook also runs for subagent tools, so a subagent's
# Bash/Edit calls still ask.
WITHOUT_CARD = frozenset(
    {
        "Read",
        "Glob",
        "Grep",
        "LS",
        "NotebookRead",
        "TaskOutput",
        "TaskGet",
        "TaskList",
        "ToolSearch",
        "ListAgents",
        "CronList",
        "TodoWrite",
        "TaskCreate",
        "TaskUpdate",
        "TaskStop",
        "KillShell",
        "Task",
        "Agent",
    }
)


# SDK diagnostics may contain a malformed CLI frame or stderr. A filter is
# required: uvicorn's dictConfig can re-enable previously disabled loggers.
# Suppress before dispatch to *any* handler, including root/Sentry/capture.
class _NoDiagnostics(logging.Filter):
    def filter(self, record):
        return False


for _name in (
    "claude_agent_sdk",
    "claude_agent_sdk._internal.query",
    "claude_agent_sdk._internal.transport.subprocess_cli",
    "claude_agent_sdk._internal.message_parser",
):
    logging.getLogger(_name).addFilter(_NoDiagnostics())


class ClaudeProcess(VendorProcess):
    async def open(self):
        self.client = None
        self.ready = asyncio.Event()
        self.tools = {}

    def start_turn(self, blocks):
        if self.turn is not None:
            raise self.refusal("turn_in_progress", "already has a turn in progress")
        self.ready.clear()
        self.finishing = False
        super().start_turn(blocks)

    def options(self):
        # SDK env is merged over os.environ, so explicitly blank everything
        # outside the allowlist. Never let ambient API credentials supersede
        # this agent's signed-in account or enable diagnostic transcripts.
        variables = dict.fromkeys(os.environ, "")
        variables.update(self.backend.environment())
        # Empty is not false for the bundled CLI's connector gate.
        variables["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
        # Explicit env allowlists must not reintroduce plugin side-loading.
        for name in variables:
            if (
                name.startswith("CLAUDE_CODE_PLUGIN_")
                or name == "CLAUDE_CODE_DESKTOP_SKILLS_PLUGIN_DIR"
            ):
                variables[name] = ""
        orbit_mcp = self.backend.mcp_server()
        if (grant := current_grant.get()) is not None:
            orbit_mcp["env"][TURN_ENV] = json.dumps(grant.scope, separators=(",", ":"))
        return ClaudeAgentOptions(
            model=self.backend.selected_model(),
            cli_path=self.backend.settings.command[0],
            cwd=self.workspace,
            env=variables,
            session_id=None if self.resuming else self.session_id,
            resume=self.session_id if self.resuming else None,
            tools={"type": "preset", "preset": "claude_code"},
            # 2.1.310 omits Glob/Grep on Linux unless explicitly allowed.
            allowed_tools=["Read", "Glob", "Grep"],
            hooks={"PreToolUse": [HookMatcher(hooks=[self.before_tool])]},
            setting_sources=[],
            strict_mcp_config=True,
            # User/project plugin enablement and hooks come from settings
            # sources, which are empty. No plugin directories are supplied.
            plugins=[],
            settings=json.dumps({"disableClaudeAiConnectors": True}),
            mcp_servers={"orbit": orbit_mcp},
            system_prompt={
                "type": "preset",
                "preset": "claude_code",
                "append": instructions_text(
                    self.backend.instructions(), orbit_instructions=current_orbit_instructions.get()
                )
                or "",
            },
            permission_mode="default",
            can_use_tool=self.can_use_tool,
            include_partial_messages=True,
            max_buffer_size=MAX_AGENT_MESSAGE_BYTES,
            stderr=lambda line: None,
        )

    async def execute(self, blocks):
        self.tools, self.streamed, self.error = {}, False, None
        options = self.options()
        transport = ConfiguredTransport(
            [*self.jail_prefix, *self.backend.settings.command], options
        )
        self.client = ClaudeSDKClient(options=options, transport=transport)
        try:
            # Start and close the SDK from this task: its structured resources
            # must not cross task ownership. No whole-turn timeout is applied.
            async with asyncio.timeout(OPEN_TIMEOUT_SECONDS):
                await self.client.connect()
                await self.client.query(self.prompt_blocks(blocks), session_id=self.session_id)
            self.ready.set()
            async for message in self.client.receive_response():
                if isinstance(message, ResultMessage):
                    self.finishing = True
                    self.resuming = True
                    return self.result(message)
                await self.update(message)
            raise self.refusal("agent_stopped", "closed its output without finishing the turn")
        except TimeoutError:
            raise self.refusal(
                "agent_timeout",
                f"did not open the turn within {OPEN_TIMEOUT_SECONDS} segundos",
                {"timeout_ms": OPEN_TIMEOUT_SECONDS * 1000},
            ) from None
        except ProcessError as exc:
            numbers = {"exit_status": exc.exit_code} if type(exc.exit_code) is int else None
            raise self.refusal(
                "agent_stopped", "its process exited during the turn", numbers
            ) from None
        except CLIConnectionError as exc:
            if isinstance(exc.__cause__, OSError):
                raise launch_failure(
                    "claude-code", self.backend.settings.command[0], exc.__cause__
                ) from None
            raise self.refusal(
                "agent_start_failed", f"could not connect to {self.backend.settings.command[0]}"
            ) from None
        except CLIJSONDecodeError as exc:
            # The pinned SDK's overrun is an explicit framing error. Use
            # only that fixed marker, never the arbitrary frame it received.
            if exc.line.startswith("JSON message exceeded maximum buffer size of "):
                raise self.refusal(
                    "agent_stopped",
                    f"sent a message larger than {MAX_AGENT_MESSAGE_BYTES} bytes",
                    {"max_bytes": MAX_AGENT_MESSAGE_BYTES},
                ) from None
            raise self.refusal(
                "agent_protocol",
                "sent an invalid JSON message",
            ) from None
        finally:
            self.ready.set()
            await self.client.disconnect()
            self.client = None

    def prompt_blocks(self, blocks):
        async def prompt():
            content = []
            for block in blocks:
                if isinstance(block, TextBlock):
                    content.append({"type": "text", "text": block.text})
                elif isinstance(block, ImageBlock):
                    content.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": block.mime,
                                "data": base64.b64encode(block.data).decode(),
                            },
                        }
                    )
            yield {
                "type": "user",
                "message": {"role": "user", "content": content},
                "parent_tool_use_id": None,
                "session_id": self.session_id,
            }

        return prompt()

    def result(self, message):
        if self.error == "authentication_failed":
            raise self.auth_failure()
        if self.error == "rate_limit" or message.api_error_status == 429:
            raise self.limit_failure()
        if message.terminal_reason in {"aborted_streaming", "aborted_tools"}:
            return "interrupted"
        causes = {
            "billing_error": "could not use account billing",
            "invalid_request": "refused the request format",
            "server_error": "reported a Claude service failure",
            "model_capacity": "has no available capacity for that model",
        }
        if self.error == "max_output_tokens":
            raise self.refusal(
                "agent_turn_unfinished",
                "exhausted its response tokens",
                {"stop_reason": "max_tokens"},
            )
        if self.error in causes:
            raise self.refusal("agent_rejected", causes[self.error], {"stop_reason": self.error})
        if message.subtype not in {
            "success",
            "error_during_execution",
            "error_max_turns",
            "error_max_budget_usd",
            "error_max_structured_output_retries",
        }:
            raise self.refusal("agent_protocol", "sent an unknown result type")
        if message.subtype != "success":
            raise self.refusal(
                "agent_turn_unfinished",
                "stopped before finishing",
                {"stop_reason": message.subtype},
            )
        if message.is_error:
            numbers = (
                {"provider_status": message.api_error_status}
                if type(message.api_error_status) is int
                else None
            )
            raise self.refusal("agent_rejected", "did not finish the turn", numbers)
        return "completed"

    async def update(self, message):
        if isinstance(message, SystemMessage) and message.subtype == "init":
            if message.data.get("session_id") != self.session_id:
                raise self.refusal("agent_protocol", "changed the conversation ID")
            self.resuming = True
        elif isinstance(message, SystemMessage) and message.subtype == "api_retry":
            await self.connection.emit(
                StatusNotice(
                    self.session_id,
                    "retrying_anthropic",
                    "Anthropic tarda en contestar; reintentando",
                )
            )
        elif isinstance(message, RateLimitEvent):
            info = message.rate_limit_info
            reset = info.resets_at * 1000 if info.resets_at is not None else None
            if info.status == "rejected":
                self.limit_resets_ms = reset
            if info.utilization is not None and 0 <= info.utilization <= 1:
                self.backend.observe(
                    "usage",
                    used_percent=round(info.utilization * 100),
                    window=info.rate_limit_type,
                    resets_at_ms=reset,
                )
        elif isinstance(message, StreamEvent) and message.parent_tool_use_id is None:
            if message.event.get("type") == "message_start":
                self.streamed = False
            delta = message.event.get("delta", {})
            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                self.streamed = True
                await self.chunk(delta["text"])
        elif isinstance(message, AssistantMessage):
            top_level = message.parent_tool_use_id is None
            if top_level:
                self.error = message.error or self.error
            for block in message.content:
                if (
                    isinstance(block, SdkTextBlock)
                    and top_level
                    and not self.streamed
                    and not message.error
                ):
                    await self.chunk(block.text)
                elif isinstance(block, ToolUseBlock):
                    self.tools[block.id] = (block.name, block.input)
                    await self.connection.emit(
                        ActivityItem(
                            self.session_id, block.id, "tool", "started", block.name, block.input
                        )
                    )
                elif isinstance(block, ThinkingBlock) and top_level:
                    await self.connection.emit(
                        ActivityItem(
                            self.session_id,
                            "reasoning",
                            "reasoning",
                            "completed",
                            text=block.thinking,
                        )
                    )
        elif isinstance(message, UserMessage):
            for block in message.content if isinstance(message.content, list) else []:
                if isinstance(block, ToolResultBlock):
                    name, arguments = self.tools.pop(block.tool_use_id, ("herramienta", None))
                    await self.connection.emit(
                        ActivityItem(
                            self.session_id,
                            block.tool_use_id,
                            "tool",
                            "failed" if block.is_error else "completed",
                            name,
                            arguments,
                            cause="The tool failed" if block.is_error else None,
                            cause_code="tool_failed" if block.is_error else None,
                        )
                    )

    async def chunk(self, text):
        self.text.append(text)
        await self.connection.emit(MessageChunk(self.session_id, text))

    async def before_tool(self, event, tool_use_id, context):
        tool = event["tool_name"]
        if tool.startswith("mcp__orbit__") or tool == "AskUserQuestion":
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow" if tool in WITHOUT_CARD else "ask",
                "permissionDecisionReason": "Commands, edits and network access require permission in Orbit",
            }
        }

    async def can_use_tool(self, tool, arguments, context):
        # Orbit's MCP access groups and local system permissions already
        # decide these effects. Do not ask for the same permission twice.
        # strict_mcp_config ensures this namespace is our configured server.
        if tool.startswith("mcp__orbit__") or tool in WITHOUT_CARD:
            return PermissionResultAllow(updated_input=arguments)
        if tool == "AskUserQuestion":
            questions = arguments.get("questions", [])
            answers = await self.interactions.clarify(questions)
            if not answers:
                return PermissionResultDeny(message="Turno interrumpido", interrupt=True)
            mapped = {q["question"]: answers[str(q.get("id", i))] for i, q in enumerate(questions)}
            return PermissionResultAllow(updated_input={**arguments, "answers": mapped})
        action = (
            arguments.get("command")
            or arguments.get("file_path")
            or arguments.get("notebook_path")
            or arguments.get("url")
            or getattr(context, "title", None)
            or tool
        )
        description = f"Permission for {tool}: {action}"
        deletion = command_deletion(arguments.get("command", ""))
        choice = await self.interactions.permission(description, deletion)
        if choice == "once":
            return PermissionResultAllow(updated_input=arguments)
        return PermissionResultDeny(message="The person did not grant permission")

    async def cancel(self):
        if self.turn is None:
            return
        if not self.ready.is_set():
            # No SDK handshake yet: cancelling the task closes its owned
            # client/CLI before acknowledging the stop. Do not wait for the
            # CLI to initialize and then submit a question already stopped.
            task = self.turn
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.turn is task:
                self.turn = None
            await self.connection.emit(
                MessageComplete(self.session_id, "".join(self.text), "interrupted")
            )
            return
        if self.finishing:
            return
        async with asyncio.timeout(OPEN_TIMEOUT_SECONDS):
            await self.ready.wait()
            if self.client is not None:
                await self.client.interrupt()
        await self.interactions.expire()
