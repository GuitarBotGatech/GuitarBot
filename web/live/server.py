#!/usr/bin/env python3
"""Live chord echo: static page, chord listener, pluck-on-demand, and reset."""

from __future__ import annotations

import argparse
import os
import threading
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from tuning import tune as tu
from control.playback import PlaybackSession, get_session
from notation.events import load_config
from web.live.chords import ChordListener, arrangement_for_chord, crop_to_last_pluck, root_note

WEB_DIR = Path(__file__).resolve().parent
DEFAULT_PORT = 8000


def _env_flag(name: str) -> bool:
    value = os.environ.get(name, "")
    return value.strip().lower() in {"1", "true", "yes", "on"}


def create_app(
    *,
    dry_run: bool = False,
    record_audio: bool = False,
    session: PlaybackSession | None = None,
    listener: ChordListener | None = None,
) -> Flask:
    app = Flask(__name__)
    playback = session if session is not None else get_session()
    chords = listener if listener is not None else ChordListener()
    app.config["DRY_RUN"] = bool(dry_run)
    app.config["RECORD_AUDIO"] = bool(record_audio)
    app.config["PLAYBACK_SESSION"] = playback
    app.config["CHORD_LISTENER"] = chords
    last_lock = threading.Lock()
    last_pluck: dict | None = None

    def _set_last(result: dict | None) -> None:
        nonlocal last_pluck
        with last_lock:
            last_pluck = result

    def _get_last() -> dict | None:
        with last_lock:
            return last_pluck

    def _busy_error():
        body = {"ok": False, "error": "robot is busy"}
        _set_last(body)
        return jsonify(body), 409

    def _send_in_background(
        traj,
        telemetry_label: str = "play",
        record_audio: bool = False,
        song: dict | None = None,
    ) -> None:
        try:
            from control.playback import send_trajectory

            send_trajectory(
                traj,
                telemetry_label=telemetry_label,
                record_audio=record_audio,
                song=song,
            )
        except Exception:
            import traceback

            traceback.print_exc()
        finally:
            playback.release()

    def _root_fields(chord: str | None) -> dict:
        if not chord:
            return {"root_midi": None, "root_name": None, "string_index": None, "root_error": None}
        try:
            note = root_note(chord)
        except ValueError as exc:
            return {
                "root_midi": None,
                "root_name": None,
                "string_index": None,
                "root_error": str(exc),
            }
        return {
            "root_midi": note.midi,
            "root_name": note.name,
            "string_index": note.string_index,
            "root_error": None,
        }

    @app.get("/api/state")
    def state():
        snap = chords.snapshot()
        root = _root_fields(snap["chord"])
        error = snap["error"] or root["root_error"]
        return jsonify(
            {
                "ok": True,
                "chord": snap["chord"],
                "chord_time": snap["chord_time"],
                "root_midi": root["root_midi"],
                "root_name": root["root_name"],
                "string_index": root["string_index"],
                "listening": snap["listening"],
                "error": error,
                "playing": playback.busy_lock.locked(),
                "last_pluck": _get_last(),
            }
        )

    @app.post("/api/pluck")
    def pluck():
        snap = chords.snapshot()
        if snap["error"] and not snap["chord"]:
            body = {"ok": False, "error": snap["error"]}
            _set_last(body)
            return jsonify(body), 503
        chord = snap["chord"]
        if not chord:
            body = {"ok": False, "error": "no chord yet"}
            _set_last(body)
            return jsonify(body), 400

        payload = request.get_json(silent=True) or {}
        try:
            bpm = float(payload.get("bpm", 60))
        except (TypeError, ValueError):
            body = {"ok": False, "error": "bpm must be a number"}
            _set_last(body)
            return jsonify(body), 400

        if not playback.try_acquire():
            return _busy_error()

        try:
            note = root_note(chord)
            song = arrangement_for_chord(chord, bpm=bpm)
            traj = crop_to_last_pluck(
                playback.play_arrangement(song, send=False, release_at_end=False),
                song,
            )
            playback.last_position = traj[-1, :].copy()
            playback.parser.initial_point = playback.last_position.tolist()
        except Exception as exc:
            playback.release()
            body = {"ok": False, "error": str(exc)}
            _set_last(body)
            return jsonify(body), 400

        duration_s = float(traj.shape[0] * tu.TIME_STEP)
        body = {
            "ok": True,
            "chord": chord,
            "root_midi": note.midi,
            "root_name": note.name,
            "string_index": note.string_index,
            "bpm": float(song["song"]["meta"]["bpm"]),
            "plucks": len(song["song"]["tracks"][0]["events"]),
            "shape": [int(traj.shape[0]), int(traj.shape[1])],
            "duration_s": duration_s,
            "dry_run": bool(app.config["DRY_RUN"]),
        }
        _set_last(body)

        if app.config["DRY_RUN"]:
            playback.release()
            return jsonify(body)

        worker = threading.Thread(
            target=_send_in_background,
            args=(traj, "play", bool(app.config["RECORD_AUDIO"]), song),
            daemon=True,
            name="guitarbot-live-pluck",
        )
        worker.start()
        return jsonify(body)

    @app.post("/reset")
    def reset_robot():
        if not playback.try_acquire():
            return _busy_error()

        try:
            traj = playback.reset(send=False)
        except Exception as exc:
            playback.release()
            return jsonify({"ok": False, "error": str(exc)}), 400

        body = {
            "ok": True,
            "shape": [int(traj.shape[0]), int(traj.shape[1])],
            "duration_s": float(traj.shape[0] * tu.TIME_STEP),
            "dry_run": bool(app.config["DRY_RUN"]),
        }

        if app.config["DRY_RUN"]:
            playback.release()
            return jsonify(body)

        worker = threading.Thread(
            target=_send_in_background,
            args=(traj, "reset", False),
            daemon=True,
            name="guitarbot-live-reset",
        )
        worker.start()
        return jsonify(body)

    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/<path:filename>")
    def static_files(filename: str):
        return send_from_directory(WEB_DIR, filename)

    return app


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="GuitarBot live chord echo")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="HTTP port")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan trajectories but do not send UDP to OpenCR",
    )
    parser.add_argument(
        "--record-audio",
        action="store_true",
        help="Record the AudioBox while a note is sent to the robot",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the web UI in a browser tab",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Interpretation config YAML (default: configs/default.yaml)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    dry_run = bool(args.dry_run or _env_flag("GUITARBOT_DRY_RUN"))
    record_audio = bool(args.record_audio)
    tu.graph = False

    config = load_config(args.config)
    listener = ChordListener()
    listener.start()
    app = create_app(
        dry_run=dry_run,
        record_audio=record_audio,
        session=PlaybackSession(config=config),
        listener=listener,
    )
    url = f"http://{args.host}:{args.port}/"
    print(f"GuitarBot live server on {url}")
    print("  GET  /api/state  latest chord")
    print("  POST /api/pluck  root of the latest chord")
    print("  POST /reset      home motors")
    print(f"  dry_run={dry_run}")
    print(f"  record_audio={record_audio}")
    print(f"  config={args.config or 'configs/default.yaml'}")

    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()

    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
