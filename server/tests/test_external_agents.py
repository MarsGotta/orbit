"""Public agents-v1 requests against an isolated hub and its Mac WebSocket."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from conftest import device
from support_app import client

from orbit_hub.cli import administer, parser
from orbit_hub.storage import Store

BASE = "/v1/agents"
PROMPT = "Synthetic prompt for Ada Vale at Birch Workshop"


def admin(environment, capsys, *args):
    command = parser().parse_args(["--config", "fictional.toml", "agents", *args])
    administer(environment[0], command)
    return capsys.readouterr().out.strip()


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def refused(response, status, code):
    assert response.status_code == status, (response.status_code, response.text[:300])
    assert response.json()["code"] == code
    return response.json()["refusal"]


def receive(mac, event, turn=None):
    while True:
        frame = mac.receive_json()
        if frame["event"] == event and (turn is None or turn == frame["id"]):
            return frame["data"]
        assert frame["event"] != "error", frame


def send(mac, text=PROMPT, **extra):
    turn = str(uuid4())
    mac.send_json(
        {
            "v": 1,
            "id": turn,
            "method": "chat.send",
            "params": {"agent_id": "birch", "text": text, **extra},
        }
    )
    return receive(mac, "chat.session", turn)["session_id"], turn


def events(http, auth, **query):
    result = http.get(BASE + "/events", headers=auth, params=query)
    assert result.status_code == 200, result.text
    return result.json()


def turn_path(conversation, turn):
    return f"{BASE}/conversations/{conversation}/turns/{turn}"


def claim(http, auth, target, key=None):
    return http.post(
        target + "/claim", headers={**auth, "Idempotency-Key": key or str(uuid4())}, json={}
    )


def publish(http, auth, target, grant, output, key=None):
    return http.post(
        target + "/outputs",
        headers={**auth, "Idempotency-Key": key or str(uuid4())},
        json={"grant": grant, **output},
    )


@pytest.fixture
def external(environment, capsys):
    token = admin(environment, capsys, "add-external", "--id", "birch", "--name", "Birch")
    assert len(token.splitlines()) == 1
    owner = device(environment[1], "Ada’s Mac")
    return headers(token), headers(owner["token"])


def test_separate_credential_boundary(environment):
    owner = device(environment[1])
    with client(environment) as http:
        refused(http.get(BASE + "/me", headers=headers(owner["token"])), 401, "credential_invalid")
        refused(http.get(BASE + "/events"), 401, "credential_invalid")


def test_two_conversations_replay_without_duplicate_execution_or_history(environment, external):
    agent, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        ready = receive(mac, "ready")
        [visible] = [entry for entry in ready["agents"] if entry["id"] == "birch"]
        assert visible["name"] == "Birch" and visible["kind"] == "external"
        me = http.get(BASE + "/me", headers=agent).json()
        assert me["agent_id"] == "birch" and me["name"] == "Birch"
        assert me["version"] == "agents-v1"
        assert set(me["permissions"]) == {"events:read", "messages:write"}
        a, t1 = send(mac, "First fictional conversation")
        b, t2 = send(mac, "Second fictional conversation")
        first = events(http, agent)
        assert events(http, agent) == first
        e1, e2 = first["events"]
        assert [(e["conversation_id"], e["turn_id"]) for e in (e1, e2)] == [(a, t1), (b, t2)]
        assert e1["event_id"] != e2["event_id"] and e1["seq"] < e2["seq"]
        assert e2["type"] == "message.received"
        assert "Second fictional conversation" in e2["data"]["text"]
        p1, p2 = turn_path(a, t1), turn_path(b, t2)
        key = str(uuid4())
        receipt = claim(http, agent, p1, key)
        assert receipt.status_code == 200, receipt.text
        assert claim(http, agent, p1, key).json() == receipt.json()
        grant = receipt.json()["grant"]
        refused(claim(http, agent, p1), 409, "attempt_substituted")
        assert [e["event_id"] for e in events(http, agent)["events"]] == [e2["event_id"]]
        refused(claim(http, agent, turn_path(a, t2)), 404, "conversation_unassigned")
        output = {"type": "message", "text": "First fictional answer"}
        refused(publish(http, agent, p2, grant, output), 409, "attempt_substituted")
        sent = str(uuid4())
        stored = publish(http, agent, p1, grant, output, sent)
        assert stored.status_code == 200, stored.text
        assert publish(http, agent, p1, grant, output, sent).json() == stored.json()
        refused(
            publish(http, agent, p1, grant, {**output, "text": "Different"}, sent),
            409,
            "idempotency_collision",
        )
        assert (
            publish(
                http, agent, p1, grant, {"type": "turn.finished", "status": "completed"}
            ).status_code
            == 200
        )
        assert receive(mac, "chat.completed", t1)["text"] == output["text"]
        assert publish(http, agent, p1, grant, output, sent).json() == stored.json()
        refused(publish(http, agent, p1, grant, output), 409, "turn_closed")
        grant2 = claim(http, agent, p2).json()["grant"]
        assert grant2 != grant
        for seq, text in [(1, "First draft"), (2, "Replacement draft")]:
            result = publish(
                http, agent, p2, grant2, {"type": "text.progress", "seq": seq, "text": text}
            )
            assert result.status_code == 200, result.text
        refused(
            publish(http, agent, p2, grant2, {"type": "text.progress", "seq": 1, "text": "Old"}),
            409,
            "progress_out_of_order",
        )
        snapshot = receive(mac, "state.snapshot")
        while not any("turn" in row for row in snapshot["sessions"]):
            snapshot = receive(mac, "state.snapshot")
        [replaced] = snapshot["sessions"]
        assert (
            replaced["session_id"] == b
            and replaced["turn"]["answer"]["text"] == "Replacement draft"
        )
        observation_id = str(uuid4())
        mac.send_json(
            {"v": 1, "id": observation_id, "method": "chat.observe", "params": {"session_id": b}}
        )
        observed = receive(mac, "state.snapshot", observation_id)["sessions"][0]
        assert observed["turn"]["answer"]["text"] == "Replacement draft"
        for conversation, expected in [
            (a, ["First fictional conversation", "First fictional answer"]),
            (b, ["Second fictional conversation"]),
        ]:
            history = http.get(f"/v1/sessions/{conversation}/messages", headers=mac_auth).json()
            assert [row["text"] for row in history["messages"]] == expected


def test_claimed_cancellation_is_delivered_and_fences_results(environment, external):
    agent, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        prior = events(http, agent)
        target = turn_path(conversation, turn)
        grant = claim(http, agent, target).json()["grant"]
        stop = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": stop,
                "method": "chat.interrupt",
                "params": {"session_id": conversation, "turn_id": turn},
            }
        )
        receive(mac, "chat.interrupted", stop)
        [cancel] = events(http, agent, after=prior["cursor"])["events"]
        assert (cancel["type"], cancel["conversation_id"], cancel["turn_id"]) == (
            "turn.cancel_requested",
            conversation,
            turn,
        )
        refused(
            publish(http, agent, target, grant, {"type": "message", "text": "Too late"}),
            409,
            "turn_cancelled",
        )
        done = publish(http, agent, target, grant, {"type": "turn.finished", "status": "cancelled"})
        assert done.status_code == 200, done.text
        assert receive(mac, "chat.completed", turn)["status"] == "cancelled"


def test_the_conversation_keeps_the_state_of_its_external_turn(environment, external):
    agent, mac_auth = external

    def stored(conversation):
        return environment[1].chat.session(None, conversation)["status"]

    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        assert stored(conversation) == "streaming"
        target = turn_path(conversation, turn)
        grant = claim(http, agent, target).json()["grant"]
        stop = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": stop,
                "method": "chat.interrupt",
                "params": {"session_id": conversation, "turn_id": turn},
            }
        )
        receive(mac, "chat.interrupted", stop)
        assert stored(conversation) == "interrupting"
        done = publish(http, agent, target, grant, {"type": "turn.finished", "status": "cancelled"})
        assert done.status_code == 200, done.text
        assert stored(conversation) == "completed"


def test_revoke_cuts_waiting_reads_and_old_claims(environment, external, capsys, monkeypatch):
    agent, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        after = events(http, agent)["cursor"]
        target = turn_path(conversation, turn)
        grant = claim(http, agent, target).json()["grant"]
        entered = Event()
        original = environment[1].external_agents.event_page

        def watch(*args, **kwargs):
            result = original(*args, **kwargs)
            entered.set()
            return result

        monkeypatch.setattr(environment[1].external_agents, "event_page", watch)
        with ThreadPoolExecutor() as threads:
            pending = threads.submit(
                http.get, BASE + "/events", headers=agent, params={"after": after, "wait": 20}
            )
            assert entered.wait(5)
            admin(environment, capsys, "revoke", "birch")
            refused(pending.result(timeout=5), 401, "credential_revoked")
        refused(claim(http, agent, target), 401, "credential_revoked")
        refused(
            publish(http, agent, target, grant, {"type": "message", "text": "Revoked"}),
            401,
            "credential_revoked",
        )
        replacement = headers(admin(environment, capsys, "rotate", "birch"))
        assert http.get(BASE + "/me", headers=replacement).status_code == 200
        refused(
            publish(http, replacement, target, grant, {"type": "message", "text": "Old grant"}),
            409,
            "attempt_substituted",
        )


def test_mailbox_and_receipts_survive_hub_restart(environment, external):
    auth, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        a, t1 = send(mac)
        b, t2 = send(mac, "Synthetic second prompt")
        before = events(http, auth)
        p2 = turn_path(b, t2)
        grant = claim(http, auth, p2).json()["grant"]
        key = str(uuid4())
        output = {"type": "message", "text": "Synthetic durable answer"}
        receipt = publish(http, auth, p2, grant, output, key).json()
    settings, _, adapter = environment
    fresh = Store(settings.data_dir, settings.key_file)
    try:
        with client((settings, fresh, adapter)) as after:
            assert events(after, auth)["events"] == before["events"][:1]
            assert publish(after, auth, p2, grant, output, key).json() == receipt
            assert (
                publish(
                    after, auth, p2, grant, {"type": "turn.finished", "status": "completed"}
                ).status_code
                == 200
            )
            assert claim(after, auth, turn_path(a, t1)).status_code == 200
            history = after.get(f"/v1/sessions/{b}/messages", headers=mac_auth).json()
            assert [row["text"] for row in history["messages"]] == [
                "Synthetic second prompt",
                output["text"],
            ]
    finally:
        fresh.close()


def test_permission_and_assignment_are_checked_on_agent_routes(environment, external, capsys):
    birch, mac_auth = external
    reader = headers(
        admin(
            environment,
            capsys,
            "add-external",
            "--id",
            "elm",
            "--name",
            "Elm",
            "--permission",
            "events:read",
        )
    )
    writer = headers(
        admin(
            environment,
            capsys,
            "add-external",
            "--id",
            "fir",
            "--name",
            "Fir",
            "--permission",
            "messages:write",
        )
    )
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        refused(http.get(BASE + "/events", headers=writer), 403, "permission_missing")
        target = turn_path(*send(mac, agent_id="elm"))
        assert events(http, birch)["events"] == []
        refused(claim(http, birch, target), 404, "conversation_unassigned")
        refused(claim(http, writer, target), 403, "permission_missing")
        grant = claim(http, reader, target).json()["grant"]
        refused(
            publish(http, reader, target, grant, {"type": "message", "text": "No write"}),
            403,
            "permission_missing",
        )
        assert (
            publish(
                http, reader, target, grant, {"type": "turn.finished", "status": "completed"}
            ).status_code
            == 200
        )
        assert http.get("/v1/sessions", headers=birch).status_code == 401


def test_event_page_count_bytes_and_cursor_expiry(environment, external, monkeypatch):
    agent, mac_auth = external
    from orbit_hub.external_agents.protocol import RETENTION_SECONDS
    from orbit_hub.external_agents.routes import AgentRoutes

    now = [1_001_000]
    monkeypatch.setattr(AgentRoutes, "now_ms", lambda self: now[0])
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        start = events(http, agent)["cursor"]
        targets = [send(mac, f"Birch memo {i}") for i in range(9)]
        first = events(http, agent, after=start)
        assert len(first["events"]) == 8
        second = events(http, agent, after=first["cursor"])
        assert [
            (row["conversation_id"], row["turn_id"]) for row in first["events"] + second["events"]
        ] == targets
        cutoff = second["cursor"]
        # The 108 KiB of escaped text fits an incoming Mac frame. Three such
        # mailbox entries cannot share a 256 KiB agent response.
        targets = [send(mac, "\x01" * 18_000) for _ in range(3)]
        response = http.get(BASE + "/events", headers=agent, params={"after": cutoff})
        assert response.status_code == 200, response.text
        assert len(response.content) <= 256 * 1024
        page = response.json()
        assert [(row["conversation_id"], row["turn_id"]) for row in page["events"]] == targets[:2]
        late = events(http, agent, after=page["cursor"])
        assert [row["turn_id"] for row in late["events"]] == [targets[-1][1]]
        refused(
            http.get(BASE + "/events", headers=agent, params={"after": "not-a-cursor"}),
            400,
            "cursor_invalid",
        )
        now[0] += (RETENTION_SECONDS + 1) * 1000
        refused(
            http.get(BASE + "/events", headers=agent, params={"after": cutoff}),
            410,
            "cursor_expired",
        )
        assert len(events(http, agent)["events"]) == 8  # unclaimed survives cursor age


def test_body_limit_and_failed_admission_leave_no_orphan_message(
    environment, external, monkeypatch
):
    from orbit_hub.errors import HubError

    auth, mac_auth = external
    repository = environment[1].external_agents
    original = repository.mailbox.append
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        target = turn_path(*send(mac))
        grant = claim(http, auth, target).json()["grant"]
        response = http.post(
            target + "/outputs",
            headers={**auth, "Idempotency-Key": str(uuid4())},
            content=b" " * (256 * 1024 + 1),
        )
        refusal = refused(response, 413, "too_large")
        assert refusal["bytes"] == 256 * 1024 + 1
        assert refusal["max_bytes"] == 256 * 1024
        assert (
            publish(
                http, auth, target, grant, {"type": "turn.finished", "status": "completed"}
            ).status_code
            == 200
        )

        def abort(*_args):
            raise HubError("event_too_large", "Synthetic post-admission failure")

        monkeypatch.setattr(repository.mailbox, "append", abort)
        conversation = target.split("/")[-3]
        failed = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": failed,
                "method": "chat.send",
                "params": {"session_id": conversation, "text": "Rolled back prompt"},
            }
        )
        assert receive(mac, "error", failed)["code"] == "event_too_large"
        assert events(http, auth)["events"] == []
        history = http.get(f"/v1/sessions/{conversation}/messages", headers=mac_auth).json()[
            "messages"
        ]
        assert [row["text"] for row in history] == [PROMPT]
        monkeypatch.setattr(repository.mailbox, "append", original)
        assert send(mac, session_id=conversation)[0] == conversation


def test_installation_open_turn_quota_matches_the_refusal(environment, external):
    auth, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        oldest = send(mac)
        for i in range(63):
            send(mac, f"Birch enquiry {i}")
        turn = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": turn,
                "method": "chat.send",
                "params": {"agent_id": "birch", "text": "Over the slot limit"},
            }
        )
        refused_turn = receive(mac, "error", turn)
        assert refused_turn["code"] == "mailbox_full"
        assert (refused_turn["refusal"]["count"], refused_turn["refusal"]["max"]) == (64, 64)
        target = turn_path(*oldest)
        grant = claim(http, auth, target).json()["grant"]
        assert (
            publish(
                http, auth, target, grant, {"type": "turn.finished", "status": "completed"}
            ).status_code
            == 200
        )
        send(mac)


def test_stop_reaches_active_turn_with_a_newer_send_waiting(environment, external, monkeypatch):
    from orbit_hub.runtime.send import TurnSender

    auth, mac_auth = external
    waiting = Event()
    cancelled = Event()
    repository = environment[1].external_agents
    settle, cancel = TurnSender._turn_settled, repository.cancel

    async def watch_waiting(sender, session_id):
        if sender.runtime.conversations.waiting(session_id):
            waiting.set()
        return await settle(sender, session_id)

    def watch_cancel(*args):
        outcome = cancel(*args)
        cancelled.set()
        return outcome

    monkeypatch.setattr(TurnSender, "_turn_settled", watch_waiting)
    monkeypatch.setattr(repository, "cancel", watch_cancel)
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        prior = events(http, auth)
        target = turn_path(conversation, turn)
        grant = claim(http, auth, target).json()["grant"]
        queued, stop = str(uuid4()), str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": queued,
                "method": "chat.send",
                "params": {"session_id": conversation, "text": "Birch follow-up"},
            }
        )
        assert waiting.wait(5)
        mac.send_json(
            {
                "v": 1,
                "id": stop,
                "method": "chat.interrupt",
                "params": {"session_id": conversation, "turn_id": turn},
            }
        )
        assert cancelled.wait(5), "Stop waited for the send that depends on this turn ending"
        receive(mac, "chat.interrupted", stop)
        assert [
            item["turn_id"] for item in events(http, auth, after=prior["cursor"])["events"]
        ] == [turn]
        assert (
            publish(
                http, auth, target, grant, {"type": "turn.finished", "status": "cancelled"}
            ).status_code
            == 200
        )
        assert receive(mac, "chat.session", queued)["session_id"] == conversation


def test_registration_cannot_take_over_a_historical_agent_id(environment, capsys):
    from orbit_hub.errors import HubError

    store = environment[1]
    owner = device(store)
    session = store.chat.create_session(owner["device_id"], "former", "old", "old", "old", 1001)
    store.chat.append_message(session, "user", "Invented prior conversation", now_ms=1001000)
    with pytest.raises(HubError) as failure:
        admin(environment, capsys, "add-external", "--id", "former", "--name", "Birch")
    assert failure.value.code == "agent_id_taken"
    assert not capsys.readouterr().out


def test_stop_before_claim_discards_the_message_and_keeps_cancel_event(environment, external):
    auth, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        prior = events(http, auth)
        stop = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": stop,
                "method": "chat.interrupt",
                "params": {"session_id": conversation, "turn_id": turn},
            }
        )
        receive(mac, "chat.interrupted", stop)
        refused(claim(http, auth, turn_path(conversation, turn)), 409, "turn_cancelled")
        [cancel] = events(http, auth, after=prior["cursor"])["events"]
        assert cancel["type"] == "turn.cancel_requested" and cancel["turn_id"] == turn
        assert (
            send(mac, text="Birch can start a different turn", session_id=conversation)[0]
            == conversation
        )


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("failed", "external_turn_failed"),
        ("uncertain", "outcome_unknown"),
    ],
)
def test_failure_cause_and_uncertain_outcome_remain_distinct(environment, external, status, code):
    auth, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        target = turn_path(conversation, turn)
        grant = claim(http, auth, target).json()["grant"]
        if status == "failed":
            refused(
                publish(http, auth, target, grant, {"type": "turn.finished", "status": status}),
                422,
                "failure_cause_required",
            )
        outcome = publish(
            http,
            auth,
            target,
            grant,
            {
                "type": "turn.finished",
                "status": status,
                "cause": "synthetic_deadline",
            },
        )
        assert outcome.status_code == 200 and outcome.json()["status"] == status
        failure = receive(mac, "error", turn)
        assert failure["code"] == code and failure["refusal"]["cause"] == "synthetic_deadline"
        history = http.get(f"/v1/sessions/{conversation}/messages", headers=mac_auth).json()[
            "messages"
        ]
        assert [row["role"] for row in history] == ["user"]


def test_progress_replaces_a_preview_the_hub_forgot_on_restart(environment, external):
    auth, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        conversation, turn = send(mac)
        target = turn_path(conversation, turn)
        grant = claim(http, auth, target).json()["grant"]
        first = {"type": "text.progress", "seq": 1, "text": "Draft the Birch plan"}
        assert publish(http, auth, target, grant, first).status_code == 200
        assert receive(mac, "chat.delta", turn)["text"] == first["text"]
    with (
        client(environment) as restarted,
        restarted.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        receive(mac, "ready")
        receive(mac, "state.snapshot")
        second = {"type": "text.progress", "seq": 2, "text": "Rewrite the Birch plan"}
        assert publish(restarted, auth, target, grant, second).status_code == 200
        frame = mac.receive_json()
        assert frame["event"] == "state.snapshot", "A delta can append to the Mac's earlier preview"
        [replacement] = frame["data"]["sessions"]
        assert (
            replacement["turn_id"] == turn
            and replacement["turn"]["answer"]["text"] == second["text"]
        )
