"""Check 19: an unanswered silence question closes and saves a recording.

The Mac plays nothing. Every wait observes a fact, with its budget derived
from the production quiet/answer, sample delivery, drain and HTTP constants.
The interface's presses and readings use the in-app bridge through Interface.

"""

from __future__ import annotations

from checks import _fact, _tree
from harness_copy import Messages
from harness_copy import text as copy_text
from meeting_control_checks import listed
from meeting_controls import wait_hub

NAMES = Messages(
    {19: "A silent recording asks, closes without an answer and shows a terminal note"}
)
NOT_COVERED = ()


def bounds(rust_constant) -> dict[str, tuple[float, str]]:
    quiet = rust_constant("crates/orbit-core/src/silence.rs", "RECORDING_SILENCE_MS") / 1000
    answer = rust_constant("crates/orbit-core/src/silence.rs", "RECORDING_ANSWER_MS") / 1000
    delivery = (
        rust_constant("crates/orbit-core/src/audio_signal.rs", "SAMPLE_DELIVERY_TIMEOUT_MS") / 1000
    )
    drain = rust_constant("crates/orbit-core/src/lib.rs", "FINALIZING_TIMEOUT_MS") / 1000
    http = rust_constant("crates/orbit-hub-client/src/hub.rs", "HUB_HTTP_TIMEOUT_SECONDS")
    # The real run re-asked every 3–16 s. That is not a PCM delivery bound.
    # Allow one answer interval for a positive post-expiry observation; absence
    # remains a test timeout, never permission for production to close.
    return {
        "silence-question": (
            quiet + delivery,
            "RECORDING_SILENCE_MS plus SAMPLE_DELIVERY_TIMEOUT_MS for the tick and pushed notice",
        ),
        "silence-saved": (
            2 * answer + delivery + drain + http,
            (
                "RECORDING_ANSWER_MS to answer, one more answer interval for a fresh quiet observation, "
                "SAMPLE_DELIVERY_TIMEOUT_MS for its tick, then FINALIZING_TIMEOUT_MS and HUB_HTTP_TIMEOUT_SECONDS for normal save"
            ),
        ),
        "silence-hub": (
            drain + http,
            "FINALIZING_TIMEOUT_MS plus HUB_HTTP_TIMEOUT_SECONDS for sealed chunks and closure to reach the test hub",
        ),
    }


def record_without_answer(test) -> None:
    with test.step("a silent recording ends and is saved without an answer", (19,), critical=False):
        ui, main = test.ui, test.main
        ui.press(main, copy_text("shell.record"), ("AXButton",), first=True)
        ui.press(
            main,
            copy_text("meeting.sourceMicrophone"),
            ("AXRadioButton",),
            contains=True,
        )
        ui.press(main, copy_text("meeting.record"), ("AXButton",))
        recording = test.wait_mac("recording")
        evidence = test.ev["silence"] = {"recording": recording}
        evidence["question"] = test.wait_mac("silence-question", recording["id"])
        test.measure(
            "screen",
            ui.read_until(
                main,
                "silence-question",
                copy_text("notices.recording_silence_question.text"),
                lambda text: copy_text("notices.recording_silence_question.text") in text,
                test.bounds["screen"][0],
            ),
        )
        # No say, keep, finish or other input while the question waits.
        evidence["saved"] = test.wait_mac("silence-saved", recording["id"])
        evidence["hub"] = wait_hub(
            test,
            "silence-hub",
            recording["id"],
            lambda kept: (
                not kept["deleted"]
                and kept["rows"].get("chunks", 0) > 0
                and kept["rows"].get("recording_manifests", 0) > 0
            ),
        )
        evidence["note"] = test.wait_mac("note", recording["id"])
        ui.press(main, copy_text("shell.notes"), ("AXLink",), first=True)
        title = evidence["saved"]["title"]
        test.measure(
            "screen",
            ui.read_nodes_until(
                main,
                "silence-meetings",
                None,
                lambda nodes: title in (listed(nodes, line=copy_text("noteScreen.noSpeech")) or []),
                test.bounds["screen"][0],
            ),
        )


def c19_saved(ev: dict) -> tuple[bool, str]:
    evidence = _fact(ev, "silence")
    recording = evidence["recording"]
    ident = recording.get("id")
    if not ident or ident in (
        ev.get("recording", {}).get("id"),
        ev.get("discard", {}).get("recording", {}).get("id"),
    ):
        return False, "the silence check did not start its own recording"
    question = evidence.get("question", {})
    if (
        question.get("code") != "recording_silence_question"
        or question.get("recording_id") != ident
    ):
        return False, "the current recording's silence question was not observed"
    if not any(
        copy_text("notices.recording_silence_question.text") in node.text()
        for node in _tree(ev, "silence-question")
    ):
        return False, "the silence question did not appear in the interface"
    saved = evidence.get("saved", {})
    if saved.get("recording_id") != ident or saved.get("capture") != "closed":
        return False, "the silent recording did not close through the normal save"
    kept = evidence.get("hub", {})
    chunks = kept.get("rows", {}).get("chunks", 0)
    if (
        chunks <= 0
        or kept.get("deleted")
        or kept.get("rows", {}).get("recording_manifests", 0) <= 0
    ):
        return False, "the closed silent recording has no chunks and closure on the hub"
    note = evidence.get("note", {})
    reason = note.get("error") or {}
    words, groups = reason.get("words"), reason.get("segments")
    if (
        note.get("recording_id") != ident
        or note.get("phase") != "failed"
        or reason.get("code") != "no_speech"
        or type(words) is not int
        or words != 0
        or type(groups) is not int
        or groups < 0
    ):
        return False, f"the silent recording did not end with no_speech and its counts: {note}"
    rows = _tree(ev, "silence-meetings")
    if saved.get("title") not in (listed(rows) or []):
        return (
            False,
            f"""the saved silent recording is missing from {copy_text("shell.notes")}""",
        )
    if saved.get("title") not in (listed(rows, line=copy_text("noteScreen.noSpeech")) or []):
        return False, "the silent recording's row does not say that no speech was detected"
    return (
        True,
        (
            f"question unanswered; recording saved with {chunks} hub chunks; "
            f"note closed with no_speech ({words} words, {groups} completed groups)"
        ),
    )


CHECKS = {19: c19_saved}
