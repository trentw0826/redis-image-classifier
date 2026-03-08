"""
log_viewer.py — Real-time tail viewer for the Redis log stream.

Usage:
    python log_viewer.py              # tail last 20 entries and stream new ones
    python log_viewer.py --tail 50    # start with the last 50 entries
    python log_viewer.py --dump       # print ALL stored entries and exit
    python log_viewer.py --filter web_server  # only show entries from a script

Press Ctrl-C to stop.
"""

import argparse
import json
import sys
import time

import redis

import settings

# ANSI colour codes for a nicer terminal experience
_COLOURS = {
    "run_web_server":   "\033[94m",   # blue
    "run_model_server": "\033[92m",   # green
    "stress_test":      "\033[93m",   # yellow
}
_RESET  = "\033[0m"
_BOLD   = "\033[1m"
_DIM    = "\033[2m"


def _colour_for(script: str) -> str:
    for key, code in _COLOURS.items():
        if key in script:
            return code
    return "\033[95m"   # magenta for anything else


def _fmt(entry: dict) -> str:
    """Format a single log entry as a coloured, aligned string."""
    script = entry.get("script", "?")
    colour = _colour_for(script)
    ts     = entry.get("timestamp", "?")
    server = entry.get("server", "?")
    action = entry.get("action", "?")
    return (
        f"{_DIM}{ts}{_RESET}  "
        f"{colour}{_BOLD}{script:<20}{_RESET}  "
        f"{_DIM}[{server}]{_RESET}  "
        f"{action}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Tail the Redis application log.")
    parser.add_argument("--tail",   type=int,  default=20,
                        help="Number of recent entries to show on start (default: 20)")
    parser.add_argument("--dump",   action="store_true",
                        help="Print all stored log entries and exit")
    parser.add_argument("--filter", type=str,  default=None,
                        help="Only show entries whose 'script' field contains this string")
    args = parser.parse_args()

    db = redis.StrictRedis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        db=settings.REDIS_DB,
        decode_responses=True,
    )

    def matches(entry: dict) -> bool:
        if args.filter is None:
            return True
        return args.filter in entry.get("script", "") or args.filter in entry.get("action", "")

    if args.dump:
        # Print every stored entry and exit
        raw_entries = db.lrange(settings.LOG_LIST, 0, -1)
        for raw in raw_entries:
            try:
                entry = json.loads(raw)
                if matches(entry):
                    print(_fmt(entry))
            except json.JSONDecodeError:
                print(raw)
        return

    # ------------------------------------------------------------------ #
    # Tail mode: print the last N entries, then poll for new ones.        #
    # ------------------------------------------------------------------ #
    total = db.llen(settings.LOG_LIST)
    start = max(0, total - args.tail)
    seen  = total   # index of the next entry we haven't printed yet

    # Print historical tail
    raw_entries = db.lrange(settings.LOG_LIST, start, -1)
    for raw in raw_entries:
        try:
            entry = json.loads(raw)
            if matches(entry):
                print(_fmt(entry))
        except json.JSONDecodeError:
            print(raw)

    print(f"\n{_DIM}--- streaming new entries (Ctrl-C to stop) ---{_RESET}\n")

    try:
        while True:
            current_len = db.llen(settings.LOG_LIST)
            if current_len > seen:
                new_entries = db.lrange(settings.LOG_LIST, seen, current_len - 1)
                for raw in new_entries:
                    try:
                        entry = json.loads(raw)
                        if matches(entry):
                            print(_fmt(entry), flush=True)
                    except json.JSONDecodeError:
                        print(raw, flush=True)
                seen = current_len
            time.sleep(0.1)   # poll every 100 ms — low overhead, near real-time
    except KeyboardInterrupt:
        print(f"\n{_DIM}Viewer stopped.{_RESET}")


if __name__ == "__main__":
    main()
