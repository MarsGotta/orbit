"""Naming the voices of one recording: whole voices, or one turn alone.

It reads the transcript as `turns` shows it and keeps the names in
`repository`, which `turns` reads them from.
"""

from ..protocol import HubError
from . import repository, turns


def rename(
    store,
    device: str,
    recording: str,
    names: dict[str, str | None],
    keys: set[str],
    now: float,
    *,
    turn=None,
) -> None:
    """Apply `names` over the stored ones; None returns a voice to its default name.

    `keys` are the recording's speakers: a name for any other key is refused,
    because nothing would ever show it.
    """
    for key in names:
        if turn is None and key not in keys:
            raise HubError(
                "unknown_speaker",
                f"The recording has no such speaker; it has {len(keys)}",
                numbers={"field": "names", "speakers": len(keys)},
            )
    clean = {
        key: None if name is None else repository.person_name(name, f"names.{key}")
        for key, name in names.items()
    }
    with store.transaction() as db:
        repository.require(db, device, recording)
        # Read and validate inside the write transaction: the final result may
        # replace a draft between the HTTP snapshot and this write.
        transcript = turns.read(store, db, device, recording)
        current = repository.speaker_changes(store, db, device, recording)
        if turn is not None:
            _name_turn(current, transcript, turn, clean)
        else:
            _name_voices(current, transcript, clean)
        repository.save_speaker_changes(store, db, device, recording, current, now)


def _name_turn(current: dict, transcript, turn, clean: dict) -> None:
    """Name one turn alone: its voice joins a same-named one of its track, or
    becomes a voice of its own; without a name it returns to its voice's."""
    selected = next(
        (
            item
            for item in turns.merge_segments(list(transcript.segments))
            if item.at_ms == turn.at_ms and item.speaker_key == turn.speaker_key
        ),
        None,
    )
    if selected is None:
        raise HubError(
            "turn_no_longer_exists",
            "The turn is no longer in the transcript",
            http_status=409,
            numbers={"at_ms": turn.at_ms, "turns": len(transcript.turns)},
        )
    if len(clean) != 1:
        raise HubError(
            "invalid_parameters",
            "A turn allows only one name",
            numbers={"names": len(clean), "max": 1},
        )
    track = selected.track
    end = selected.end_ms or selected.at_ms + 1
    target, name = next(iter(clean.items()))
    identity = f"turn_{track}_{selected.at_ms}_{end}"
    current["turns"] = [
        item
        for item in current["turns"]
        if not (
            item["track"] == track and item["start_ms"] == selected.at_ms and item["end_ms"] == end
        )
    ]
    if name is not None:
        existing = next(
            (s.key for s in transcript.speakers if s.name == name and s.track == track),
            None,
        )
        target = existing or identity
        current["names"][target] = name
        current["turns"].append(
            {"track": track, "start_ms": selected.at_ms, "end_ms": end, "speaker_key": target}
        )


def _name_voices(current: dict, transcript, clean: dict) -> None:
    """Name whole voices: a name another voice of the track has merges them."""
    live_keys = {s.key for s in transcript.speakers}
    if not set(clean) <= live_keys:
        raise HubError(
            "unknown_speaker",
            "The speaker is no longer in the transcript",
            numbers={"speakers": len(live_keys)},
        )
    for key, name in clean.items():
        if name is None:
            current["names"].pop(key, None)
            current["same_as"].pop(key, None)
        else:
            track = next(s.track for s in transcript.speakers if s.key == key)
            existing = next(
                (
                    s.key
                    for s in transcript.speakers
                    if s.key != key and s.name == name and s.track == track
                ),
                None,
            )
            if existing is not None:
                current["same_as"][key] = existing
            current["names"][key] = name
