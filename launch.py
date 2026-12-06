#!/usr/bin/env python3
"""Launch the GuitarBot web UI and play/reset HTTP server."""

import argparse

from tuning.gen_tune_h import tune_h_is_current
from web.live.server import main as live_main
from web.player.server import main as player_main


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch the GuitarBot stack")
    parser.add_argument(
        "--config",
        default=None,
        help="Interpretation config YAML (default: configs/default.yaml)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the web UI in a new browser tab",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan trajectories but do not send UDP to OpenCR",
    )
    parser.add_argument(
        "--record-audio",
        action="store_true",
        help="Record the AudioBox while a song is sent to the robot",
    )
    parser.add_argument("--port", type=int, default=8000, help="HTTP port")
    parser.add_argument(
        "--ui",
        choices=("player", "live"),
        default="player",
        help="Which web UI to serve (default: player)",
    )
    args = parser.parse_args()

    if not tune_h_is_current():
        print(
            "WARNING: tuning/tune.py does not match the firmware's tune.h. The pluckers "
            "will not play what tune.py says. Run `python -m tuning.tune`, then reflash "
            "the OpenCR."
        )

    argv = ["--port", str(args.port)]
    if args.config:
        argv += ["--config", args.config]
    if args.no_browser:
        argv.append("--no-browser")
    if args.dry_run:
        argv.append("--dry-run")
    if args.record_audio:
        argv.append("--record-audio")
    main = live_main if args.ui == "live" else player_main
    main(argv)


if __name__ == "__main__":
    main()
