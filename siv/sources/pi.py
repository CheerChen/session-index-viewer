"""Pi agent sessions under ~/.pi/agent/sessions.

Per-session JSONL files whose records are a small tagged union:
  {type:"session", id, timestamp, cwd}          — one per file, the meta row
  {type:"model_change", modelId, provider}      — model switches
  {type:"message", message:{role, content, ...}} — the conversation

message.role is one of user / assistant / toolResult. content is a list of
blocks (type text / thinking / toolCall). Assistant messages carry a
per-turn `usage` object (input / output / cacheRead / cacheWrite /
reasoning / totalTokens) and `model`, which we aggregate into the shared
usage shape. Parsed via the same glob candidate list as Claude/Codex.
"""

import glob
import os
from datetime import datetime

from ..config import PI_GLOB
from ..io_util import read_records
from ..text import usable_user_text
from .jsonl_files import cached_entry, collect_jsonl, delete_file_session, file_messages


def _text_blocks(content):
    """Join visible text blocks; ignore thinking / toolCall blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )


def _duration_s(first_ts, last_ts):
    if not first_ts or not last_ts:
        return 0
    try:
        a = datetime.fromisoformat(first_ts.replace("Z", "+00:00"))
        b = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
        return max(0, int((b - a).total_seconds()))
    except ValueError:
        return 0


def _parent_signature(reference):
    # Synced logs retain the original machine's absolute path. Resolve only
    # within the local Pi session store, using the UUID-bearing filename.
    name = reference.replace("\\", "/").rsplit("/", 1)[-1]
    if not name.endswith(".jsonl"):
        return None
    matches = glob.glob(os.path.join(os.path.dirname(PI_GLOB), glob.escape(name)))
    if len(matches) != 1:
        return None
    path = matches[0]
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return path, stat.st_mtime_ns, stat.st_size


def _usage_records(records):
    for record in records:
        message = record.get("message") or {}
        if record.get("type") == "message" and message.get("role") == "assistant" and message.get("usage"):
            yield record.get("id"), message


def _inherited_usage(records, parent, session_id):
    if not parent:
        return None
    parent_meta = next((r for r in parent if r.get("type") == "session"), {})
    if not parent_meta.get("id") or parent_meta["id"] == session_id:
        return None
    parent_usage = dict(_usage_records(parent))
    if None in parent_usage or "" in parent_usage:
        return None
    inherited = set()
    saw_new = False
    for entry_id, message in _usage_records(records):
        if not entry_id:
            return None
        if entry_id not in parent_usage:
            saw_new = True
        elif saw_new or parent_usage[entry_id] != message:
            return None
        else:
            inherited.add(entry_id)
    return inherited


def _active_branch(records):
    """Entries on the path from the leaf (last entry) back to the root.

    Pi resumes at the last appended entry. Version-1 logs have no tree
    links and are read as one linear branch.
    """
    entries = [r for r in records if r.get("type") != "session"]
    if not any("parentId" in r for r in entries):
        return entries
    by_id = {r["id"]: r for r in entries if r.get("id")}
    path = []
    seen = set()
    current = next((r for r in reversed(entries) if r.get("id")), None)
    while current is not None and current["id"] not in seen:
        seen.add(current["id"])
        path.append(current)
        current = by_id.get(current.get("parentId"))
    path.reverse()
    return path


def _measured_usage(record):
    """(context tokens, usage, message) of a turn Pi trusts for context size.

    Same rule as Pi's footer: aborted, errored and all-zero responses carry
    no valid usage.
    """
    message = record.get("message") or {}
    if record.get("type") != "message" or message.get("role") != "assistant":
        return None
    if message.get("stopReason") in ("aborted", "error"):
        return None
    usage = message.get("usage") or {}
    tokens = int(usage.get("totalTokens") or 0) or sum(
        int(usage.get(key) or 0) for key in ("input", "output", "cacheRead", "cacheWrite")
    )
    return (tokens, usage, message) if tokens > 0 else None


def _context_status(records):
    """Latest context, compactions and latest cache reuse on the active branch.

    The window is left empty: logs do not record it (see siv.pi_models).
    """
    latest = None
    latest_at = -1
    compacted_at = -1
    compactions = 0
    selected = None
    for index, record in enumerate(_active_branch(records)):
        if record.get("type") == "compaction":
            compactions += 1
            compacted_at = index
        elif record.get("type") == "model_change" and record.get("provider") and record.get("modelId"):
            selected = {"provider": record["provider"], "model": record["modelId"]}
        else:
            measured = _measured_usage(record)
            if measured:
                latest, latest_at = measured, index

    status = {
        "latest_context": None,
        "context_pending": compacted_at > latest_at,
        # Pi writes a compaction entry every time, so the count is reliable;
        # the entry does not say whether it was automatic.
        "compactions": {"total": compactions, "auto": None},
        "latest_cache": None,
        "model_ref": selected,
    }
    if latest is None:
        return status
    tokens, usage, message = latest
    # Limits follow the physical model that answered, which a virtual
    # selection in model_change does not name.
    if message.get("provider") and message.get("model"):
        status["model_ref"] = {"provider": message["provider"], "model": message["model"]}
    if not status["context_pending"]:
        status["latest_context"] = {"tokens": tokens, "window": None, "window_source": None}
    cache_read = int(usage.get("cacheRead") or 0)
    prompt = int(usage.get("input") or 0) + cache_read + int(usage.get("cacheWrite") or 0)
    if prompt > 0:
        status["latest_cache"] = {
            "percent": round(cache_read / prompt * 100, 1),
            "before_compaction": status["context_pending"],
        }
    return status


def parse_pi(records):
    meta = next((r for r in records if r.get("type") == "session"), None)
    if not meta:
        return None

    session_id = meta.get("id") or ""
    parent_ref = meta.get("parentSession")
    parent_sig = _parent_signature(parent_ref) if parent_ref else None
    inherited = set()
    usage_scope = "session"
    if parent_ref:
        try:
            parent = read_records(parent_sig[0]) if parent_sig else None
        except OSError:
            parent = None
        inherited = _inherited_usage(records, parent, session_id)
        usage_scope = "branch" if inherited is not None else "unknown"

    first_user = ""
    last_user = ""
    last_assistant = ""
    first_ts = meta.get("timestamp") or ""
    last_ts = ""
    model = ""

    input_tokens = 0
    output_tokens = 0
    cache_read = 0
    cache_write = 0
    tool_calls = 0
    user_turns = 0
    messages = 0
    peak_context = 0

    for record in records:
        ts = record.get("timestamp") or ""
        if ts:
            last_ts = ts
        if record.get("type") != "message":
            continue
        message = record.get("message") or {}
        role = message.get("role")
        content = message.get("content")

        if role == "user":
            text = _text_blocks(content)
            if text and usable_user_text(text):
                if not first_user:
                    first_user = text
                last_user = text
                user_turns += 1
                messages += 1
        elif role == "assistant":
            messages += 1
            text = _text_blocks(content)
            if text and text.strip():
                last_assistant = text
            if isinstance(content, list):
                tool_calls += sum(
                    1
                    for b in content
                    if isinstance(b, dict) and b.get("type") == "toolCall"
                )
            usage = message.get("usage") or {}
            if usage:
                peak_context = max(peak_context, int(usage.get("totalTokens") or 0))
                if inherited is not None and record.get("id") not in inherited:
                    input_tokens += int(usage.get("input") or 0)
                    output_tokens += int(usage.get("output") or 0)
                    cache_read += int(usage.get("cacheRead") or 0)
                    cache_write += int(usage.get("cacheWrite") or 0)
            if message.get("model"):
                model = message["model"]

    if not last_assistant:
        return None

    sort_ts = last_ts or first_ts
    if not sort_ts or not session_id:
        return None

    usage = None
    if peak_context or input_tokens or output_tokens or tool_calls or user_turns or model or parent_ref:
        usage = {
            "input_tokens": input_tokens if inherited is not None else None,
            "output_tokens": output_tokens if inherited is not None else None,
            "cache_read_tokens": cache_read if inherited is not None else None,
            "cache_creation_tokens": cache_write if inherited is not None else None,
            "token_scope": usage_scope,
            "tool_calls": tool_calls,
            "user_turns": user_turns,
            "messages": messages,
            "peak_context_tokens": peak_context,
            "duration_s": _duration_s(first_ts, sort_ts),
            "model": model,
            **_context_status(records),
        }

    return {
        "source": "pi",
        "sort_ts": sort_ts,
        "cwd": meta.get("cwd", ""),
        "session_id": session_id,
        "title": "",
        "first_user": first_user,
        "last_user": last_user,
        "last_assistant": last_assistant,
        "usage": usage,
        "parent_ref": parent_ref,
        "parent_signature": parent_sig,
    }


def _parent_current(entry):
    if not entry or not entry.get("parent_ref"):
        return True
    return _parent_signature(entry["parent_ref"]) == entry["parent_signature"]


def cached_pi_entry(path, parser=parse_pi):
    return cached_entry(path, parser, dependencies_current=_parent_current)


def collect(limit):
    """Return up to `limit` Pi session entries (mtime-sorted candidates)."""
    return collect_jsonl(PI_GLOB, "pi", parse_pi, limit, load_entry=cached_pi_entry)


def _session_id(record):
    if record.get("type") != "session":
        return ""
    return record.get("id") or ""


def _events(records):
    """user / assistant message records; toolResult rows are skipped."""
    for record in records:
        if record.get("type") != "message":
            continue
        msg = record.get("message") or {}
        role = msg.get("role")
        content = msg.get("content")
        ts = record.get("timestamp") or ""
        if role == "user":
            yield {"role": "user", "content": _text_blocks(content), "created_at": ts}
        elif role == "assistant":
            blocks = content if isinstance(content, list) else []
            yield {
                "role": "assistant",
                "content": _text_blocks(content),
                "thinking": "\n".join(
                    b.get("thinking", "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "thinking"
                ).strip(),
                "tool_calls": sum(
                    1
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "toolCall"
                ),
                "created_at": ts,
            }


def messages(session_id, page=1, page_size=50, expand=False):
    return file_messages(
        PI_GLOB, session_id, _session_id, _events, page, page_size, expand
    )


def delete_session(session_id):
    """Trash the .jsonl whose session meta record carries this id."""
    return delete_file_session(PI_GLOB, session_id, _session_id)
