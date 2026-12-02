"""The read loop of a Mac's socket.

It reads one frame at a time and never waits for one to be answered: it
checks the frame, takes its reservation (its operation id, or the safety
target of an interrupt or a denial), then hands the answer to a lane
(`ws_dispatch`). Only a `ping` and a `device.reply` are answered in the loop,
because neither waits for anything.
"""

import asyncio
import json

from pydantic import ValidationError

from . import safety
from .errors import HubError
from .genui import CAPABILITY_HEADER
from .genui.action import validate as validate_ui_action
from .log import bind_op, report
from .protocol import PARAMETERS, Frame, SendParams, UiActionParams, emit
from .runtime.send import UiActionTurn
from .turns import TurnState, can_start_turn
from .ws_dispatch import dispatch, in_conversation_lane, in_lane
from .ws_frames import METHODS, MethodRoute, Socket, error_event, failed
from .ws_replies import device_reply


async def read_frames(socket: Socket) -> None:
    while True:
        raw = await socket.ws.receive_text()
        request_id = None
        frame = None
        # A frame that does not parse still gets an op for its error.
        bind_op(None)
        try:
            frame = _parse(socket, raw)
            bind_op(frame.op if frame.op is not None else frame.id)
            request_id = frame.uuid()
            if not socket.store.devices.is_active(socket.device):
                raise HubError("revoked", "Device revoked")
            if METHODS[frame.method] is MethodRoute.DEVICE_REPLY:
                device_reply(socket, frame, request_id)
                continue
            await _request(socket, frame, request_id)
        except (ValidationError, ValueError, json.JSONDecodeError):
            if frame is not None and frame.method == "chat.send":
                socket.runtime.log_chat_rejection("invalid_request")
            socket.queue.put_nowait(
                error_event("invalid_request", "Message violates the contract", request_id)
            )
        except HubError as exc:
            if frame is not None and frame.method == "chat.send":
                socket.runtime.log_chat_rejection(exc.code, exc.numbers)
            socket.queue.put_nowait(
                error_event(exc.code, str(exc), request_id, numbers=exc.numbers)
            )
        except Exception as failure:  # noqa: BLE001 - never expose secret-bearing upstream exceptions
            response = failed(socket, failure, request_id)
            if frame is not None and frame.method == "chat.send":
                socket.runtime.log_chat_rejection(response["data"]["code"])
            socket.queue.put_nowait(response)


def _parse(socket: Socket, raw: str) -> Frame:
    frame_bytes = len(raw.encode())
    if frame_bytes > socket.settings.max_frame_bytes:
        raise HubError(
            "too_large",
            "Message too large",
            numbers={
                "resource": "message",
                "bytes": frame_bytes,
                "max_bytes": socket.settings.max_frame_bytes,
            },
        )
    return Frame.model_validate_json(raw)


async def _request(socket: Socket, frame, request_id) -> None:
    """Reserve one request and hand its answer to its lane."""
    params = PARAMETERS[frame.method].model_validate(frame.params)
    if frame.method == "chat.ui.action":
        _ui_action(socket, frame, params, request_id)
        return
    safe_control = frame.method == "chat.interrupt" or (
        frame.method == "approval.respond" and not params.approved
    )
    safety_target = None
    if safe_control:
        if not params.turn_id:
            raise HubError("turn_id_required", "Control requires the original turn identity")
        safety_target = safety.target_key(
            frame.method, params.session_id, params.turn_id, getattr(params, "request_id", "")
        )
        cached = _reserve_control(socket, frame, params, request_id, safety_target)
    elif frame.method not in {"ping", "chat.observe"}:
        cached = socket.store.operations.reserve(
            socket.device, request_id, frame.model_dump(exclude={"op"})
        )
    else:
        cached = None
    if cached is not None:
        socket.queue.put_nowait(cached)
        return

    def answer():
        return dispatch(socket, frame, params, request_id, safety_target)

    route = METHODS[frame.method]
    if route is MethodRoute.IN_LOOP:
        await answer()
    elif route is MethodRoute.CONVERSATION_LANE:
        in_conversation_lane(socket, params.session_id, answer)
    else:
        # A prompt or an answer to a question runs in its own lane, so controls
        # and pings are answered while the agent has not acknowledged it, and
        # an answer is never held behind a cut parked with a waiting message.
        # The lane is never cancelled: its receipt is durable and a submit
        # that may have reached the agent is not retried.
        in_lane(socket, answer)


def _ui_action(socket: Socket, frame: Frame, params: UiActionParams, request_id: str) -> None:
    if socket.ws.headers.get(CAPABILITY_HEADER) != "1":
        raise HubError("ui_action_opt_in", "This connection has not opted into generated chat UI")
    chat, operations = socket.store.chat, socket.store.operations
    chat.session(socket.device, params.session_id)
    payload = frame.model_dump(exclude={"op"})
    if operations.get(socket.device, request_id) is not None:
        try:
            cached = operations.reserve(socket.device, request_id, payload)
        except HubError as error:
            if error.code != "outcome_unknown":
                raise
            saved = chat.action_receipt(socket.device, params.session_id, request_id)
            if saved is not None:
                socket.queue.put_nowait(emit("chat.ui.action.accepted", saved, request_id))
                return
            queues = socket.runtime.ui_action_waiters.get(request_id)
            if queues is None:
                raise
            # At most one outbound queue's capacity of replies per live socket;
            # a duplicate never takes another place in the conversation.
            for queue in queues.keys() - socket.runtime.listeners:
                del queues[queue]
            queues[socket.queue] = min(queues.get(socket.queue, 0) + 1, socket.queue.maxsize)
            return
        if cached is not None:
            socket.queue.put_nowait(cached)
            return

    values = validate_ui_action(chat.action_surface(params.session_id, params.message_id), params)
    send = SendParams(
        session_id=params.session_id,
        client_id=request_id,
        text=f"UI action {json.dumps(params.action, ensure_ascii=False)} on surface {params.surface_id}: {values}",
    )
    operations.reserve(socket.device, request_id, payload)
    socket.runtime.ui_action_waiters[request_id] = {socket.queue: 1}
    in_lane(socket, lambda: _answer_ui_action(socket, params, request_id, send))


async def _answer_ui_action(
    socket: Socket, params: UiActionParams, request_id: str, send: SendParams
) -> None:
    runtime, store = socket.runtime, socket.store

    def accepted(message_id: int) -> None:
        data = {"session_id": params.session_id, "message_id": str(message_id)}
        response = emit("chat.ui.action.accepted", data, request_id)
        try:
            store.operations.finish(socket.device, request_id, response)
        except Exception:  # noqa: BLE001 - the encrypted row is already the durable receipt
            report(event="ui_action_receipt_write_failed", code="ui_action_receipt_write_failed")
        _deliver_ui_action(socket, request_id, response)

    turn = UiActionTurn(params.model_dump(exclude={"session_id"}, exclude_none=True), accepted)
    try:
        try:
            await runtime.sender.send(send, request_id, ui_action=turn)
            return
        except HubError as error:
            refusal = error_event(error.code, str(error), request_id, numbers=error.numbers)
        except Exception as error:  # noqa: BLE001 - action content must stay out of diagnostics
            refusal = failed(socket, error, request_id)
        if request_id in runtime.ui_action_waiters:
            saved = store.chat.action_receipt(socket.device, params.session_id, request_id)
            if saved is None:
                store.operations.release(socket.device, request_id)
                _deliver_ui_action(socket, request_id, refusal)
                return
            accepted(int(saved["message_id"]))
        refusal["data"]["session_id"] = params.session_id
        await runtime.publish(refusal)
    except Exception as error:  # noqa: BLE001 - action content must stay out of diagnostics
        _deliver_ui_action(socket, request_id, failed(socket, error, request_id))
    finally:
        runtime.forget_commit(request_id)


def _deliver_ui_action(socket: Socket, request_id: str, response: dict) -> None:
    runtime = socket.runtime
    queues = runtime.ui_action_waiters.pop(request_id, {})
    for queue in queues.keys() & runtime.listeners:
        for _ in range(queues[queue]):
            try:
                queue.put_nowait(response)
            except asyncio.QueueFull:
                report(
                    event="slow_client_evicted", code="slow_client_evicted", device=socket.device
                )
                break


def _reserve_control(socket: Socket, frame, params, request_id, target) -> dict | None:
    """The durable reservation of an interrupt or a denial, by its target."""
    runtime, store, device = socket.runtime, socket.store, socket.device
    live_targets = {
        safety.target_key("chat.interrupt", session, turn)
        for session, turn in runtime.turn_ids.items()
        if not can_start_turn(TurnState(store.chat.session(device, session)["status"]))
    }
    live_targets.update(
        safety.target_key("approval.respond", owner, runtime.turn_ids[owner], interaction)
        for interaction, (owner, kind, _) in runtime.pending.items()
        if kind == "approval" and owner in runtime.turn_ids
    )
    # An interrupt parked with a send still waiting keeps its receipt, or the
    # same interrupt sent again would be applied twice.
    live_targets.update(
        safety.target_key("chat.interrupt", session, waiting)
        for session, waiting in runtime.conversations.waiting_sends()
    )
    return safety.reserve(
        store,
        device,
        request_id,
        frame.model_dump(exclude={"op"}),
        target=target,
        session_id=params.session_id,
        turn_id=params.turn_id,
        live_targets=live_targets,
        validate=lambda method=frame.method, parameters=params: runtime.safety_target(
            method, parameters
        ),
    )
