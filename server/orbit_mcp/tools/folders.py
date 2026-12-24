"""The Mac folders the user gave the assistant: list, search and read in any
of them; write, make folders, move and send to the Trash in those at «Read and
change»."""

from __future__ import annotations

import base64
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent

from .. import files
from ..bridge import MAX_FILE_WRITE_BYTES
from ..hub import HubClient, HubClientError, validate_parameters
from .runner import MacName, ToolRunner, ok, text


def _present(**values) -> dict:
    return {key: value for key, value in values.items() if value is not None}


def _read_content(result: dict) -> CallToolResult:
    if result["content"] == "image":
        data = result.get("data_base64")
        if not isinstance(data, str) or result.get("mime_type") != "image/png":
            raise HubClientError("invalid_response")
        try:
            base64.b64decode(data, validate=True)
        except (ValueError, TypeError):
            raise HubClientError("invalid_response") from None
        return ok(
            ImageContent(type="image", data=data, mimeType="image/png"),
            text(files.render_read(result)),
        )
    return ok(text(files.render_read(result)))


async def _change(hub_client: HubClient, device_id: str, capability: str, parameters: dict):
    """A change, asked once: what it did, or why not, or that it is unknown.
    Nothing here repeats it."""
    answer = await hub_client.device_request(device_id, capability, parameters)
    if answer.get("outcome") != "performed" or not isinstance(answer.get("result"), dict):
        raise files.change_failure(answer, capability)
    return ok(text(files.render_change(answer["result"])))


_CHANGE_RULE = (
    "Only in folders the Orbit user set to «Read and change» (orbit_files_list says each "
    "folder's level); in a «Read only» folder it is refused with folder_read_only. Orbit never "
    "repeats a change on its own: if its outcome is unknown, check with orbit_files_list or "
    "orbit_files_read before asking again."
)


def register(server: MCPServer, runner: ToolRunner) -> None:
    hub_client = runner.hub_client

    @server.tool(
        description=(
            "Lists the Mac folders the Orbit user gave the assistant and, with path, their contents: folders, files with sizes and links. Without path, reports each folder, whether it opens and its level: «Read only» or «Read and change». Reading works in every one of them. Large folders are paginated: the response gives after_index to continue."
        ),
        structured_output=False,
    )
    async def orbit_files_list(
        path: str | None = None,
        after_index: int | None = None,
        device: MacName = None,
    ) -> CallToolResult:
        async def operation(select):
            parameters = _present(path=path, after_index=after_index)
            validate_parameters("files_list", parameters)
            selection = await select()
            result = await hub_client.device_request(selection.device_id, "files_list", parameters)
            return ok(text(files.render_list(result)))

        return await runner.invoke(operation, device, reaches_mac=True)

    @server.tool(
        description=(
            "Searches the Mac folders the Orbit user gave the assistant: file or folder names, ignoring case and accents, and with content=true also inside text files. path restricts the search to one folder. Has ceilings for results, traversed entries and bytes read, and reports which ceiling stopped it. Searching works in every one of those folders."
        ),
        structured_output=False,
    )
    async def orbit_files_search(
        query: str,
        path: str | None = None,
        content: bool | None = None,
        device: MacName = None,
    ) -> CallToolResult:
        async def operation(select):
            parameters = _present(query=query, path=path, content=content)
            validate_parameters("files_search", parameters)
            selection = await select()
            result = await hub_client.device_request(
                selection.device_id, "files_search", parameters
            )
            return ok(text(files.render_search(result)))

        return await runner.invoke(operation, device, reaches_mac=True)

    @server.tool(
        description=(
            "Reads a file from the Mac folders the Orbit user gave the assistant: paginated text or Markdown (after_index resumes where the previous page ended), paginated PDF text (after_page and after_index), or an image, delivered as an image. path is the absolute path returned by orbit_files_list or orbit_files_search. Nothing outside those folders, including through links or .. . Reading works in every one of those folders."
        ),
        structured_output=False,
    )
    async def orbit_files_read(
        path: str,
        after_index: int | None = None,
        after_page: int | None = None,
        device: MacName = None,
    ) -> CallToolResult:
        async def operation(select):
            parameters = _present(path=path, after_index=after_index, after_page=after_page)
            validate_parameters("files_read", parameters)
            selection = await select()
            result = await hub_client.device_request(selection.device_id, "files_read", parameters)
            return _read_content(result)

        return await runner.invoke(operation, device, reaches_mac=True)

    _register_changes(server, runner)


def _register_changes(server: MCPServer, runner: ToolRunner) -> None:
    hub_client = runner.hub_client

    @server.tool(
        description=(
            "Writes UTF-8 text to a file in the Mac folders the Orbit user gave the assistant. "
            "mode=create makes a new file and refuses if anything is already there; replace swaps "
            "the whole text of an existing file at once; append adds to the end of an existing one. "
            f"text carries at most {MAX_FILE_WRITE_BYTES} bytes: write a longer file with create "
            "and then append. " + _CHANGE_RULE
        ),
        structured_output=False,
    )
    async def orbit_files_write(
        path: str, text: str, mode: Literal["create", "replace", "append"], device: MacName = None
    ) -> CallToolResult:
        async def operation(select):
            parameters = {"path": path, "text": text, "mode": mode}
            validate_parameters("files_write", parameters)
            selection = await select()
            return await _change(hub_client, selection.device_id, "files_write", parameters)

        return await runner.invoke(operation, device, reaches_mac=True)

    @server.tool(
        description=(
            "Creates a folder at path, inside a folder that exists, in the Mac folders the Orbit "
            "user gave the assistant; refuses if anything is already there. " + _CHANGE_RULE
        ),
        structured_output=False,
    )
    async def orbit_files_make_folder(path: str, device: MacName = None) -> CallToolResult:
        async def operation(select):
            parameters = {"path": path}
            validate_parameters("files_make_folder", parameters)
            selection = await select()
            return await _change(hub_client, selection.device_id, "files_make_folder", parameters)

        return await runner.invoke(operation, device, reaches_mac=True)

    @server.tool(
        description=(
            "Moves or renames a file or folder from from_path to to_path in the Mac folders the "
            "Orbit user gave the assistant; both must be in folders at «Read and change», which "
            "may be two different ones. It never overwrites: if to_path exists it is refused. "
            "Between two volumes it is refused rather than copied and deleted. The folders the "
            "user gave are never moved themselves. " + _CHANGE_RULE
        ),
        structured_output=False,
    )
    async def orbit_files_move(
        from_path: str, to_path: str, device: MacName = None
    ) -> CallToolResult:
        async def operation(select):
            parameters = {"from": from_path, "to": to_path}
            validate_parameters("files_move", parameters)
            selection = await select()
            return await _change(hub_client, selection.device_id, "files_move", parameters)

        return await runner.invoke(operation, device, reaches_mac=True)

    @server.tool(
        description=(
            "Sends a file or folder to the Mac's Trash, from the Mac folders the Orbit user gave "
            "the assistant: nothing is deleted outright, and the answer says where it is in the "
            "Trash, from which the user can put it back. A volume without Trash refuses it. The "
            "folders the user gave are never sent to the Trash themselves. " + _CHANGE_RULE
        ),
        structured_output=False,
    )
    async def orbit_files_trash(path: str, device: MacName = None) -> CallToolResult:
        async def operation(select):
            parameters = {"path": path}
            validate_parameters("files_trash", parameters)
            selection = await select()
            return await _change(hub_client, selection.device_id, "files_trash", parameters)

        return await runner.invoke(operation, device, reaches_mac=True)
