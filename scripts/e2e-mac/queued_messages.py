"""Check 28: what is written while the agent works waits «En cola» and goes one
per turn; «Enviar ya» interrupts the turn first, and «Quitar» never sends.

Each long request keeps the agent working while the run writes behind it:
the composer takes the text through the test bridge and a real Return
(Orbit Pruebas Teclas), as a person presses it. The Mac's own topics say
what it holds (the queue's ids, the turn under way), one screen read says
what the person sees, and the order the Mac sent its frames in is the test
hub's, recorded where the hub meets the Mac's WebSocket (hub_frames.py) and
read once the hub has stopped, so «never» covers the whole run. Every wait
ends on an event; none sleeps on a clock.
"""

from __future__ import annotations

import ax_tree
from checks import Unchecked, _fact, _tree
from harness_copy import Messages
from harness_copy import text as copy_text

NAMES = Messages(
    {
        28: (
            "What is written while the agent works waits «{assistant.queue.title}» and leaves "
            "one per turn; «{assistant.queue.sendNow}» interrupts first and "
            "«{assistant.queue.remove}» never sends"
        )
    }
)
NOT_COVERED = (
    (
        "a queue across conversations, a full queue, a restart with messages queued and a "
        "message the hub refuses after it leaves the queue (COLA's report lists them for "
        "a person at the Mac)"
    ),
)
BOUNDS = {
    "queue-busy": (
        60,
        "provisional: the agent starting a turn after the message is sent, not measured",
    ),
    "queued": (10, "the queue's topic is published as soon as it changes (MIN_INTERVAL_MS 0)"),
    "queue-removed": (10, "the queue's topic is published as soon as it changes"),
}
# Invented requests. The long ones keep the agent answering for tens of
# seconds, far more than the few the run takes to queue behind them.
MESSAGES = {
    "es": {
        "long1": (
            "Escribe una lista numerada de 30 ideas inventadas para un huerto en una azotea, "
            "cada una con dos frases."
        ),
        "after1": "Cuando acabes, responde solo: hecho uno.",
        "long2": (
            "Escribe una lista numerada de 30 nombres inventados para gatos, cada uno con dos "
            "frases sobre su carácter."
        ),
        "kept": "Responde solo: este no debería salir.",
        "now": (
            "Para y escribe una lista numerada de 20 refranes inventados sobre la lluvia, cada "
            "uno con una frase que lo explique."
        ),
    },
    "en": {
        "long1": (
            "Write a numbered list of 30 invented ideas for a rooftop garden, each with two "
            "sentences."
        ),
        "after1": "When you finish, answer only: done one.",
        "long2": (
            "Write a numbered list of 30 invented names for cats, each with two sentences "
            "about its character."
        ),
        "kept": "Answer only: this one should not go out.",
        "now": (
            "Stop and write a numbered list of 20 invented sayings about rain, each with a "
            "sentence explaining it."
        ),
    },
}


def exercise(test):
    texts = MESSAGES[test.language]
    row = test.ev["queue"] = {}
    with test.step("messages written while the agent works, queued", (28,), critical=False):
        ui, main = test.ui, test.main
        ui.press(main, copy_text("shell.assistant"), ("AXLink",))
        ui.press(main, copy_text("assistant.newSession"), ("AXButton",), contains=True, first=True)
        row["first"] = _behind(test, texts["long1"], ("after1",), "queue-one")
        test.wait_mac("chat", texts["after1"])
        second = row["second"] = _behind(test, texts["long2"], ("kept", "now"), "queue-two")
        ui.press_in(main, texts["now"], copy_text("assistant.queue.sendNow"), ("AXButton",))
        second["now_turn"] = test.wait_mac("queue-busy", texts["now"])["turn"]
        ui.press_in(main, texts["kept"], copy_text("assistant.queue.remove"), ("AXButton",))
        second["removed"] = test.wait_mac("queue-removed", second["queued"]["kept"]["id"])
        test.wait_mac("chat", texts["now"])


def _behind(test, long, queued, label):
    """`long` sent; while the agent works on it, each of `queued` written and
    sent with Return; then the screen read as `label`."""
    ui, main, texts = test.ui, test.main, MESSAGES[test.language]
    composer = copy_text("assistant.composerPrefix")
    ui.type_into(main, composer, long, contains=True)
    ui.press(main, copy_text("chat.send"), ("AXButton",))
    part = {"turn": test.wait_mac("queue-busy", long)["turn"], "queued": {}}
    for name in queued:
        # Typed, which also focuses the composer; then the real key.
        ui.type_into(main, composer, texts[name], contains=True)
        test.mac.native("return")
        part["queued"][name] = test.wait_mac("queued", texts[name])
    ui.read(main, label, None)
    return part


def collect(test):
    """Once the hub has stopped: its frames that name this check's turns."""
    row = test.ev.get("queue") or {}
    ids = {row[part]["turn"] for part in ("first", "second") if part in row}
    ids |= {
        q["id"]
        for part in ("first", "second")
        for q in row.get(part, {}).get("queued", {}).values()
    }
    if ids:
        row["frames"] = test.hub_frames(ids)


# ── The check ───────────────────────────────────────────────────────────────


def _at(frames, name, **fields) -> list[int]:
    return [
        at
        for at, frame in enumerate(frames)
        if frame.get("name") == name and all(frame.get(k) == v for k, v in fields.items())
    ]


def _screen(ev, label, texts) -> str | None:
    """«En cola» on screen with `texts`, each in its item, and the composer empty."""
    nodes = _tree(ev, label)
    seen = ax_tree.all_text(nodes)
    if copy_text("assistant.queue.title") not in seen:
        return f"the screen «{label}» has no «{copy_text('assistant.queue.title')}»"
    items = {text for node in nodes if node.role == "AXGroup" for text in node.texts()}
    missing = [text for text in texts if text not in items]
    if missing:
        return f"the screen «{label}» does not list {missing} as queued"
    composer = [
        node.value or ""
        for node in nodes
        if node.role == "AXTextArea"
        and copy_text("assistant.composerPrefix") in (node.description or "")
    ]
    if composer != [""]:
        return f"the composer of «{label}» is not empty after Return: {composer}"
    return None


def _first(row, frames) -> str | None:
    turn, after = row["turn"], row["queued"]["after1"]["id"]
    completed, sent = (
        _at(frames, "chat.completed", id=turn),
        _at(frames, "chat.send", client_id=after),
    )
    if not completed:
        return "the hub never completed the first long turn"
    if len(sent) != 1:
        return f"the queued message left {len(sent)} times, not once"
    if sent[0] < completed[0]:
        return "the queued message left before the turn in progress completed"
    return None


def _second(row, frames) -> str | None:
    turn, kept, now = row["turn"], row["queued"]["kept"]["id"], row["queued"]["now"]["id"]
    interrupts = _at(frames, "chat.interrupt", turn_id=turn)
    sent_now, sent_kept = (
        _at(frames, "chat.send", client_id=now),
        _at(frames, "chat.send", client_id=kept),
    )
    if not interrupts:
        return f"«{copy_text('assistant.queue.sendNow')}» sent no chat.interrupt of the turn in progress"
    if len(sent_now) != 1 or sent_now[0] < interrupts[0]:
        return (
            f"«{copy_text('assistant.queue.sendNow')}»'s message left {len(sent_now)} times, "
            "not once after the interrupt"
        )
    if sent_kept:
        return f"the message «{copy_text('assistant.queue.remove')}» took away left anyway"
    if not (row.get("removed") or {}).get("removed"):
        return f"«{copy_text('assistant.queue.remove')}» did not take the message out of the queue"
    return None


def c28_queue(ev):
    row = _fact(ev, "queue")
    if "frames" not in row:
        raise Unchecked("the test hub's frames were never read")
    first, second = _fact(row, "first"), _fact(row, "second")
    texts = MESSAGES[ev.get("language", "es")]
    for verdict in (
        _screen(ev, "queue-one", [texts["after1"]]),
        _first(first, row["frames"]),
        _screen(ev, "queue-two", [texts["kept"], texts["now"]]),
        _second(second, row["frames"]),
    ):
        if verdict is not None:
            return False, verdict
    return True, (
        f"written during a turn, a message waited «{copy_text('assistant.queue.title')}» with the "
        "composer empty and left once, after the turn's chat.completed; "
        f"«{copy_text('assistant.queue.sendNow')}» sent chat.interrupt and then its message, "
        f"and the one «{copy_text('assistant.queue.remove')}» took away never left"
    )


CHECKS = {28: c28_queue}
