"""Live chord echo: root mapping and pluck/reset, without the microphone."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from control.playback import PlaybackSession
from tuning import tune as tu
from web.live.chords import arrangement_for_chord, root_note
from web.live.server import create_app


class _FakeChords:
    def __init__(self, chord=None, error=None, listening=False):
        self._chord = chord
        self._error = error
        self._listening = listening

    def snapshot(self):
        return {
            "chord": self._chord,
            "chord_time": None,
            "listening": self._listening,
            "error": self._error,
        }


def _pluck_events(chord: str, *, bpm: float = 60.0) -> list[dict]:
    song = arrangement_for_chord(chord, bpm=bpm)
    return song["song"]["tracks"][0]["events"]


def _client(chord=None, *, error=None, listening=False):
    session = PlaybackSession()
    listener = _FakeChords(chord=chord, error=error, listening=listening)
    app = create_app(dry_run=True, session=session, listener=listener)
    app.config["TESTING"] = True
    return app.test_client(), session


def test_root_notes():
    e_minor = root_note("E:min")
    assert e_minor.midi == 40
    assert e_minor.name == "E2"
    assert e_minor.fret == 0

    c_major = root_note("C")
    assert c_major.midi == 48
    assert c_major.name == "C3"
    assert c_major.string_index == 1
    assert c_major.fret == 3

    a_maj7 = root_note("A:maj7")
    assert a_maj7.midi == 45
    assert a_maj7.name == "A2"
    assert a_maj7.fret == 0


def test_measure_has_four_quarter_notes_locked_to_one_root():
    lead = tu.LH_PREP_TIME_BEFORE_PICK
    events = _pluck_events("E:min", bpm=60)
    assert len(events) == 4
    assert [e["timestamp"] for e in events] == [lead, lead + 1.0, lead + 2.0, lead + 3.0]
    assert {e["note"] for e in events} == {40}

    fretted = _pluck_events("C", bpm=60)
    assert [e["timestamp"] for e in fretted] == [lead, lead + 1.0, lead + 2.0, lead + 3.0]
    assert fretted[0]["note"] == 48
    assert fretted[0]["string_index"] == 1


def test_pluck_dry_run_returns_duration_and_holds_presser():
    client, session = _client("C", listening=True)
    resp = client.post("/api/pluck", json={"bpm": 60})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["root_name"] == "C3"
    assert body["root_midi"] == 48
    assert body["plucks"] == 4
    # Sent early by one prep window, and finished before the next early send.
    assert 0 < body["duration_s"] < 4.0 - 0.15
    assert body["dry_run"] is True
    # Fretted live measures keep the presser down instead of releasing at the end.
    assert session.last_position[7] == tu.LH_PRESSER_PRESSED_POS


def test_pluck_without_chord_does_not_play():
    client, _session = _client(listening=True)
    resp = client.post("/api/pluck", json={"bpm": 60})
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "no chord yet"


def test_pluck_busy_returns_409():
    client, session = _client("C", listening=True)
    assert session.try_acquire()
    try:
        resp = client.post("/api/pluck", json={"bpm": 60})
        assert resp.status_code == 409
        assert resp.get_json()["ok"] is False
    finally:
        session.release()


def test_reset_dry_run():
    client, _session = _client("E:min", listening=True)
    resp = client.post("/reset")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["shape"][0] > 0


def test_state_reports_root_of_latest_chord():
    client, _session = _client("A:maj7", listening=True)
    resp = client.get("/api/state")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["chord"] == "A:maj7"
    assert body["root_midi"] == 45
    assert body["root_name"] == "A2"
    assert body["listening"] is True
    assert body["playing"] is False


def test_serves_live_page():
    client, _session = _client()
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"GuitarBot Live" in resp.data
