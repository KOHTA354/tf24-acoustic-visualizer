"""Thin wrapper: `uv run python scripts/prepare_track.py <audio> --out-name <name>` (= `uv run tf24-prepare-track`)."""

from tf24_td.prepare_track import main

if __name__ == "__main__":
    raise SystemExit(main())
