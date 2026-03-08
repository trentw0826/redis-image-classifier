"""
redis_logger.py — Centralized Redis-backed logger.

Every running script (web server, model server, stress test, etc.) calls
`log(action)` and this module pushes a JSON-encoded entry onto a Redis list
(settings.LOG_LIST).  A separate log_viewer.py script can tail that list in
real time from anywhere on the same Redis instance.

Entry format (JSON):
{
    "server":    "<hostname>",
    "script":    "<basename of __main__ module>",
    "timestamp": "<ISO-8601 UTC>",
    "action":    "<free-form description>"
}
"""

import json
import os
import socket
import sys
from datetime import datetime, timezone

import redis

import settings

# --------------------------------------------------------------------------- #
# Module-level Redis connection — created once per process.                   #
# --------------------------------------------------------------------------- #
_db = redis.StrictRedis(
    host=settings.REDIS_HOST,
    port=settings.REDIS_PORT,
    password=settings.REDIS_PASSWORD,
    db=settings.REDIS_DB,
)

# Hostname is fixed for the lifetime of the process.
_SERVER_NAME = socket.gethostname()


def _calling_script() -> str:
    """Return the basename (no extension) of the main running script."""
    main = sys.modules.get("__main__")
    if main and hasattr(main, "__file__") and main.__file__:
        return os.path.splitext(os.path.basename(main.__file__))[0]
    return "interactive"


def log(action: str) -> None:
    """Push one log entry onto the Redis log list.

    Parameters
    ----------
    action : str
        A short, human-readable description of what just happened, e.g.
        ``"received POST /predict"``, ``"batch classified (size=8)"``.
    """
    entry = {
        "server":    _SERVER_NAME,
        "script":    _calling_script(),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "action":    action,
    }
    try:
        _db.rpush(settings.LOG_LIST, json.dumps(entry))
        # Keep the list bounded so it doesn't grow unboundedly in long runs.
        _db.ltrim(settings.LOG_LIST, -settings.LOG_MAX_ENTRIES, -1)
    except redis.RedisError as exc:
        # Never let logging crash the calling process — just print a warning.
        print(f"[redis_logger] WARNING: could not push log entry: {exc}", file=sys.stderr)
