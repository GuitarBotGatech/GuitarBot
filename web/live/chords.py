"""Harte chord labels to a single GuitarBot root pluck.

The live page does not edit a timeline. It only needs the lowest playable
root of whatever chord the recognizer last reported.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from tuning import tune as tu

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_UNPLAYABLE = {"N", "X"}


@dataclass(frozen=True)
class RootNote:
    midi: int
    string_index: int
    fret: int
    name: str


def note_name(midi: int) -> str:
    return NOTE_NAMES[midi % 12] + str(midi // 12 - 1)


def root_note(chord: str) -> RootNote:
    """Lowest MIDI root of a Harte label, then the fingering with the fewest frets.

    ``E:min`` is open E2. ``C`` is C3 on the A string (fret 3), not low-E fret 8.
    """
    label = chord.strip()
    if not label or label in _UNPLAYABLE:
        raise ValueError(f"no playable root in {chord!r}")
    root = label.split(":", 1)[0].strip()
    try:
        pitch_class = NOTE_NAMES.index(root)
    except ValueError as exc:
        raise ValueError(f"unknown chord root {root!r}") from exc

    best: tuple[int, int, int] | None = None
    for string_index, (low, high) in enumerate(tu.STRING_MIDI_RANGES):
        midi = low + (pitch_class - (low % 12)) % 12
        if midi > high:
            continue
        candidate = (midi, midi - low, string_index)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        raise ValueError(f"no playable root in {chord!r}")

    midi, fret, string_index = best
    return RootNote(midi=midi, string_index=string_index, fret=fret, name=note_name(midi))


BEATS_PER_MEASURE = 4


def arrangement_for_chord(chord: str, *, bpm: float = 60.0) -> dict:
    """One 4/4 measure of the chord root on every quarter note.

    Plucks sit one left-hand prep after the trajectory starts, then on each
    later quarter. The live page sends the measure that far ahead of the
    downbeat, so the first pick — including a fret change — lands on the beat.
    """
    note = root_note(chord)
    tempo = max(20.0, min(300.0, float(bpm)))
    beat_s = 60.0 / tempo
    lead = float(tu.LH_PREP_TIME_BEFORE_PICK)
    times = [lead + i * beat_s for i in range(BEATS_PER_MEASURE)]
    events = [
        {
            "note": note.midi,
            "string_index": note.string_index,
            "duration_s": 0.2,
            "timestamp": t,
        }
        for t in times
    ]
    return {
        "song": {
            "name": "live",
            "meta": {"bpm": tempo, "time_signature": "4/4"},
            "tracks": [
                {
                    "name": "pluck",
                    "type": "pluck",
                    "events": events,
                }
            ],
        }
    }


def crop_to_last_pluck(traj, song: dict):
    """Drop the planner's trailing hold so the send finishes before the next downbeat.

    The finger stays where the last sample left it. Reset is what lets go.
    """
    events = song["song"]["tracks"][0]["events"]
    last = max(float(event["timestamp"]) for event in events)
    tail = (int(tu.PICKER_PLUCK_MOTION_POINTS) + 2) * float(tu.TIME_STEP)
    rows = max(1, int(round((last + tail) / float(tu.TIME_STEP))))
    return traj[: min(rows, traj.shape[0])]


class ChordListener:
    """Background ``LiveChordRecognizer`` loop. The mic stays open until the process exits."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chord: str | None = None
        self._chord_time: float | None = None
        self._listening = False
        self._error: str | None = None

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "chord": self._chord,
                "chord_time": self._chord_time,
                "listening": self._listening,
                "error": self._error,
            }

    def start(self) -> None:
        threading.Thread(
            target=self._run,
            name="guitarbot-live-chords",
            daemon=True,
        ).start()

    def _run(self) -> None:
        try:
            from guitarbot_chords import LiveChordRecognizer
        except ImportError as exc:
            with self._lock:
                self._error = f"guitarbot_chords is not installed ({exc})"
            return

        try:
            with LiveChordRecognizer() as live:
                with self._lock:
                    self._listening = True
                    self._error = None
                for event in live:
                    with self._lock:
                        self._chord = event.chord
                        self._chord_time = event.time
        except Exception as exc:
            with self._lock:
                self._listening = False
                self._error = str(exc)
