"""Context windows from the local Pi model table.

Pi session logs do not record the context window a request ran with. Pi
resolves it per (provider, model) from its catalog plus models.json, so the
same model ID can have different windows under different providers. The
only exact source on this machine is Pi's own table, read once over RPC
(`get_available_models`: no model request, no session file). A session
whose (provider, model) is not in the table gets no window; nothing is
guessed from the model name.

The value describes the current configuration, not necessarily the one in
effect when the session ran, so the UI labels it as such.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time

# Re-read after this long so a Pi update or models.json edit shows up
# without restarting the server.
TTL_S = 600
TIMEOUT_S = 10

_lock = threading.Lock()
_table = None
_loaded_at = 0.0


def _pi_command():
    found = shutil.which("pi")
    if found:
        return found
    # Pi's managed install lives here; launchd PATH may not include it.
    fallback = os.path.expanduser("~/.pi/agent/bin/pi")
    return fallback if os.access(fallback, os.X_OK) else None


def _read_models(command):
    proc = subprocess.Popen(
        [command, "--mode", "rpc", "--no-session", "--no-extensions", "--offline"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )
    try:
        proc.stdin.write(json.dumps({"id": "siv-models", "type": "get_available_models"}) + "\n")
        proc.stdin.flush()
        deadline = time.monotonic() + TIMEOUT_S
        timer = threading.Timer(TIMEOUT_S, proc.kill)
        timer.start()
        try:
            for line in proc.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get("id") != "siv-models":
                    continue
                if not message.get("success"):
                    raise RuntimeError(message.get("error") or "get_available_models failed")
                return message["data"]["models"]
        finally:
            timer.cancel()
        if time.monotonic() >= deadline:
            raise TimeoutError(f"pi did not answer within {TIMEOUT_S}s")
        raise RuntimeError("pi exited without answering")
    finally:
        proc.kill()
        proc.wait()


def _load():
    command = _pi_command()
    if not command:
        print("pi_models: pi not found; Pi context windows unavailable", file=sys.stderr)
        return {}
    try:
        models = _read_models(command)
    except (OSError, RuntimeError, TimeoutError, KeyError, TypeError) as err:
        print(f"pi_models: reading the Pi model table failed: {err}", file=sys.stderr)
        return {}
    table = {}
    for model in models:
        window = model.get("contextWindow")
        if model.get("provider") and model.get("id") and isinstance(window, int) and window > 0:
            table[(model["provider"], model["id"])] = window
    return table


def table():
    global _table, _loaded_at
    with _lock:
        if _table is None or time.monotonic() - _loaded_at > TTL_S:
            _table = _load()
            _loaded_at = time.monotonic()
        return _table


def with_window(usage):
    """Copy of a Pi usage dict with the latest context's window filled in.

    The cached parse result is shared, so it is never mutated.
    """
    if not usage:
        return usage
    latest = usage.get("latest_context")
    ref = usage.get("model_ref")
    if not latest or latest.get("window") or not ref:
        return usage
    window = table().get((ref.get("provider"), ref.get("model")))
    if not window:
        return usage
    return {**usage, "latest_context": {**latest, "window": window, "window_source": "pi_config"}}
