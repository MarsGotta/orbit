"""A question of Hermes in a conversation another Mac carries on.

When a conversation moves to another Mac, the Mac it came from keeps its
connection to Hermes attached to the conversation's live session, and Hermes
asks both connections. Hermes closes a request with the first answer it gets,
and an error withdraws it: only the Mac that has the conversation answers, and
the hub refuses, naming the cause, only when no Mac can. Every Mac, person
and command here is invented (`support_shared_hermes`).
"""

import json
import logging

import pytest
from conftest import device
from support_shared_hermes import MAC_B, SharedHermes, TwoMacs

from orbit_hub.log import JsonFormatter
from orbit_hub.protocol import HubError

# Hermes's JSON-RPC code for a refusal of the hub's own (hermes_requests.py).
REFUSED = -32000
# The requests one connection keeps left to another Mac (hermes_requests.MAX_LEFT_REQUESTS).
LEFT_CEILING = 64
COMMAND = "rm -rf /srv/example/huerta-norte/borradores"
CAUSE = "No connected Mac has this conversation"


@pytest.fixture
async def macs(environment, tmp_path):
    started = []

    async def start():
        running = await TwoMacs(environment, tmp_path, SharedHermes()).start()
        started.append(running)
        return running

    yield start
    for running in started:
        await running.close()


def approval(macs, live, **values):
    return macs.hermes.ask(
        "approval",
        live,
        request_id="0123456789abcdef0123456789abcdef",
        command=COMMAND,
        description="recursive delete",
        choices=["once", "deny"],
        **values,
    )


def clarification(macs, live):
    question = {"qid": "dia", "question": "¿Qué día vamos al vivero?", "choices": ["Lunes"]}
    return macs.hermes.ask("clarify", live, questions=[question])


async def continued_on_b(macs) -> str:
    """A conversation Mac A opened, which Mac B carries on, B's turn under way."""
    session = await macs.send(macs.a, "Planifica la visita al vivero Brezo")
    await macs.finish(macs.a, session)
    assert await macs.send(macs.b, "Añade la compra de semillas", session) == session
    # One live session, attached to A's connection (client 0) and B's (1).
    assert macs.hermes.attached[macs.live(session)] == [0, 1]
    return session


@pytest.mark.parametrize("backwards", [False, True], ids=["a_first", "b_first"])
async def test_an_approval_reaches_only_the_mac_that_has_the_conversation(macs, backwards):
    macs = await macs()
    session = await continued_on_b(macs)

    asked = await approval(macs, macs.live(session), backwards=backwards)
    card = await macs.frame(macs.b, "approval.required")
    await macs.settled(macs.a)

    answers = macs.hermes.asked[asked["id"]].answers
    assert answers == [], f"Mac A answered Hermes's approval: {answers}"
    assert macs.got(macs.a, "approval.required") == []
    assert macs.a.pending == {}
    await macs.approve(macs.b, session, card["request_id"], "once")
    client, answer = await macs.hermes.closed(asked["id"])
    assert (client, answer["params"]) == (1, {"id": asked["id"], "result": {"choice": "once"}})
    # Hermes told A it was answered: nothing of it stays with A.
    await macs.settled(macs.a)
    assert [who for who, _ in macs.hermes.asked[asked["id"]].answers] == [1]
    assert macs.a.connections["default"]._requests.left == {}


async def test_a_clarification_reaches_only_the_mac_that_has_the_conversation(macs):
    macs = await macs()
    session = await continued_on_b(macs)

    asked = await clarification(macs, macs.live(session))
    card = await macs.frame(macs.b, "clarify.required")
    await macs.settled(macs.a)

    answers = macs.hermes.asked[asked["id"]].answers
    assert answers == [], f"Mac A answered Hermes's clarification: {answers}"
    assert macs.got(macs.a, "clarify.required") == []
    await macs.clarify(macs.b, session, card["request_id"], "Lunes")
    client, answer = await macs.hermes.closed(asked["id"])
    assert client == 1 and answer["method"] == "clarify.lock"
    assert answer["params"]["answer"] == "Lunes"


async def test_a_question_no_mac_can_answer_is_refused_at_once_with_its_cause(macs, caplog):
    macs = await macs()
    session = await macs.send(macs.a, "Planifica la visita al vivero Brezo")
    await macs.finish(macs.a, session)
    live = macs.live(session)
    # B takes the conversation, but Hermes does not reopen it there.
    macs.hermes.refuse_resume = True
    with pytest.raises(HubError):
        await macs.send(macs.b, "Añade la compra de semillas", session)
    assert macs.hermes.attached[live] == [0]

    with caplog.at_level(logging.INFO, logger="orbit_hub"):
        asked = await approval(macs, live)
        client, answer = await macs.hermes.closed(asked["id"])

    assert client == 0
    assert answer["error"]["code"] == REFUSED
    message = answer["error"]["message"]
    assert CAUSE in message and "approval" in message, message
    assert "update" not in message.lower()
    [record] = [r for r in caplog.records if getattr(r, "event", None) == "hermes_request_refused"]
    assert (record.route, record.device, record.session, record.code) == (
        "approval",
        macs.first,
        live,
        "no_mac_has_conversation",
    )
    logged = "\n".join(JsonFormatter().format(r) for r in caplog.records)
    assert COMMAND not in logged and "recursive delete" not in logged
    assert json.loads(JsonFormatter().format(record))["route"] == "approval"


async def test_a_question_left_to_a_mac_that_loses_hermes_is_refused_with_its_cause(macs):
    macs = await macs()
    session = await continued_on_b(macs)
    asked = await approval(macs, macs.live(session))
    await macs.frame(macs.b, "approval.required")
    await macs.settled(macs.a)
    assert macs.hermes.asked[asked["id"]].answers == []

    await macs.hermes.drop(1)

    client, answer = await macs.hermes.closed(asked["id"])
    assert client == 0
    assert answer["error"]["code"] == REFUSED
    assert CAUSE in answer["error"]["message"]
    lost = await macs.frame(macs.b, "error", lambda data: data.get("session_id") == session)
    assert lost["code"] == "outcome_unknown"
    assert macs.b.pending == {}


async def test_a_question_waits_for_its_mac_whose_app_disconnects_from_the_hub(macs):
    """Only B's app leaves the hub: B's connection to Hermes stays, and so does
    its card, as it does for a conversation that never changed Mac."""
    macs = await macs()
    session = await continued_on_b(macs)
    asked = await approval(macs, macs.live(session))
    card = await macs.frame(macs.b, "approval.required")
    macs.b.listeners.discard(macs.queues[macs.second])

    await macs.settled(macs.a)
    assert macs.hermes.asked[asked["id"]].answers == []
    returned = macs.b.subscribe()
    snapshot = returned.get_nowait()["data"]
    [pending] = [turn["pending"] for turn in snapshot["sessions"] if turn["session_id"] == session]
    assert [item["request_id"] for item in pending] == [card["request_id"]]
    await macs.approve(macs.b, session, card["request_id"], "once")
    assert (await macs.hermes.closed(asked["id"]))[0] == 1


async def test_a_question_left_to_a_mac_that_is_revoked_is_refused_with_its_cause(macs):
    macs = await macs()
    session = await continued_on_b(macs)
    asked = await clarification(macs, macs.live(session))
    await macs.frame(macs.b, "clarify.required")
    await macs.settled(macs.a)

    macs.store.devices.revoke(macs.second)
    await macs.b.revoke()

    client, answer = await macs.hermes.closed(asked["id"])
    assert client == 0 and answer["error"]["code"] == REFUSED
    assert CAUSE in answer["error"]["message"] and "clarify" in answer["error"]["message"]


async def test_a_third_mac_revoked_leaves_the_question_with_the_mac_that_has_it(macs):
    macs = await macs()
    session = await continued_on_b(macs)
    asked = await approval(macs, macs.live(session))
    card = await macs.frame(macs.b, "approval.required")
    await macs.settled(macs.a)
    third = macs.runtimes.of(device(macs.store, "Mac de prueba C")["device_id"])
    macs.store.devices.revoke(third.device)

    await third.revoke()

    await macs.settled(macs.a)
    assert macs.hermes.asked[asked["id"]].answers == []
    await macs.approve(macs.b, session, card["request_id"], "once")
    assert (await macs.hermes.closed(asked["id"]))[0] == 1


async def test_the_first_mac_takes_the_conversation_back_and_then_answers_alone(macs):
    macs = await macs()
    session = await continued_on_b(macs)
    asked = await approval(macs, macs.live(session))
    card = await macs.frame(macs.b, "approval.required")

    # While B's turn waits for its approval, A cannot take the conversation.
    with pytest.raises(HubError) as refused:
        await macs.send(macs.a, "Mejor lo hago yo", session)
    assert refused.value.code == "session_busy"
    assert refused.value.numbers["device_name"] == MAC_B
    await macs.approve(macs.b, session, card["request_id"], "deny")
    assert (await macs.hermes.closed(asked["id"]))[0] == 1
    await macs.finish(macs.b, session)

    assert await macs.send(macs.a, "¿Y el riego de la semana?", session) == session
    again = await approval(macs, macs.live(session))
    card = await macs.frame(macs.a, "approval.required")
    await macs.settled(macs.b)
    assert macs.hermes.asked[again["id"]].answers == []
    assert macs.store.chat.session(None, session)["device_id"] == macs.first
    await macs.approve(macs.a, session, card["request_id"], "once")
    client, answer = await macs.hermes.closed(again["id"])
    assert (client, answer["params"]["result"]) == (0, {"choice": "once"})


async def test_the_questions_left_to_another_mac_are_bounded_and_never_refused_for_it(macs):
    macs = await macs()
    session = await continued_on_b(macs)
    live = macs.live(session)
    asked = [await approval(macs, live) for _ in range(LEFT_CEILING + 1)]
    await macs.settled(macs.b)
    await macs.settled(macs.a)

    # A forgot the oldest to keep the newest; B refused the last one over its
    # own ceiling of open requests, which Hermes then told A was resolved.
    left = macs.a.connections["default"]._requests.left
    assert list(left) == [frame["id"] for frame in asked[1:-1]]
    [(client, refusal)] = macs.hermes.asked[asked[-1]["id"]].answers
    assert client == 1 and str(LEFT_CEILING) in refusal["error"]["message"]
    assert all(
        client != 0 for frame in asked for client, _ in macs.hermes.asked[frame["id"]].answers
    )
