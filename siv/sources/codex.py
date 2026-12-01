"""Codex sessions under ~/.codex/sessions."""

from datetime import datetime

from ..config import CODEX_GLOB
from ..text import usable_user_text
from .jsonl_files import collect_jsonl, delete_file_session, file_messages

# session_meta.originator values that mean "started by automation":
# codex_exec = `codex exec`, acpx = ACP clients (batch harnesses),
# codex_cli_rs + source:mcp = MCP-driven. codex-tui / codex_vscode are
# interactive; unknown values stay unflagged so a future interactive
# frontend isn't mislabeled.
HEADLESS_ORIGINATORS = {"codex_exec", "acpx", "codex_cli_rs"}

# codex_vscode wraps each prompt in editor context (active file, open
# tabs); the person's words follow this heading.
IDE_CONTEXT_PREFIX = "# Context from my IDE setup:"
IDE_REQUEST_MARKER = "## My request for Codex:"


def _user_prompt(text):
    if text.lstrip().startswith(IDE_CONTEXT_PREFIX):
        _, marker, request = text.partition(IDE_REQUEST_MARKER)
        return request.strip() if marker else ""
    return text


def _origin(meta):
    """(origin label, headless) from session_meta.

    Subagents (source {"subagent": ...}: guardian approval reviews, spawned
    worker threads) report the parent's codex-tui originator, so the source
    decides first.
    """
    source = meta.get("source")
    if isinstance(source, dict) and "subagent" in source:
        return "subagent", True
    originator = meta.get("originator") or ""
    return originator, originator in HEADLESS_ORIGINATORS


def codex_message_text(record, role, content_type):
    payload = record.get("payload") or {}
    if (
        record.get("type") != "response_item"
        or payload.get("type") != "message"
        or payload.get("role") != role
    ):
        return None
    content = payload.get("content") or []
    text = "\n".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == content_type
    )
    return _user_prompt(text) if role == "user" else text


def _duration_s(first_ts, last_ts):
    if not first_ts or not last_ts:
        return 0
    try:
        a = datetime.fromisoformat(first_ts.replace("Z", "+00:00"))
        b = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
        return max(0, int((b - a).total_seconds()))
    except ValueError:
        return 0


def parse_codex(records):
    meta = next(
        (r.get("payload") or {} for r in records if r.get("type") == "session_meta"),
        {},
    )

    first_user = ""
    first_ts = ""
    last_ts = ""
    model = ""
    # Codex emits cumulative totals on event_msg token_count; keep the
    # last non-null total_token_usage as the session sum.
    total_usage = None
    peak_context_tokens = 0
    latest_context = None
    latest_cache = None
    tool_calls = 0
    user_turns = 0
    messages = 0

    for record in records:
        ts = record.get("timestamp") or ""
        if ts:
            if not first_ts:
                first_ts = ts
            last_ts = ts
        rtype = record.get("type")
        payload = record.get("payload") or {}

        if rtype == "turn_context" and payload.get("model"):
            model = payload["model"]

        if rtype == "event_msg":
            etype = payload.get("type")
            if etype == "token_count":
                info = payload.get("info") or {}
                tot = info.get("total_token_usage")
                if tot:
                    total_usage = tot
                last_usage = info.get("last_token_usage") or {}
                last = last_usage.get("total_tokens")
                if isinstance(last, int) and last >= 0:
                    peak_context_tokens = max(peak_context_tokens, last)
                    window = info.get("model_context_window")
                    known = isinstance(window, int) and window > 0
                    latest_context = {
                        "tokens": last,
                        "window": window if known else None,
                        "window_source": "recorded" if known else None,
                    }
                    # Codex input already includes cached reads.
                    prompt = int(last_usage.get("input_tokens") or 0)
                    cached_in = int(last_usage.get("cached_input_tokens") or 0)
                    latest_cache = (
                        {"percent": round(cached_in / prompt * 100, 1), "before_compaction": False}
                        if prompt > 0
                        else None
                    )
            elif etype == "user_message":
                user_turns += 1

        if rtype == "response_item":
            ptype = payload.get("type")
            if ptype in ("function_call", "custom_tool_call", "web_search_call"):
                tool_calls += 1
            if ptype == "message" and payload.get("role") in ("user", "assistant"):
                messages += 1
                if payload.get("role") == "user" and not first_user:
                    text = codex_message_text(record, "user", "input_text")
                    if text and usable_user_text(text):
                        first_user = text

        if not first_user:
            text = codex_message_text(record, "user", "input_text")
            if text and usable_user_text(text):
                first_user = text

    last_user = ""
    last_assistant = ""
    for record in reversed(records):
        if not last_ts and record.get("timestamp"):
            last_ts = record["timestamp"]
        if not last_assistant:
            text = codex_message_text(record, "assistant", "output_text")
            if text and text.strip():
                last_assistant = text
        if not last_user:
            text = codex_message_text(record, "user", "input_text")
            if text and usable_user_text(text):
                last_user = text
        if last_ts and last_user and last_assistant:
            break

    # Prefer event_msg user_message count; fall back to response_item users.
    if not user_turns and first_user:
        user_turns = 1 if last_user else 0
        # Recount usable user messages if event stream omitted them.
        if user_turns:
            n = 0
            for record in records:
                text = codex_message_text(record, "user", "input_text")
                if text and usable_user_text(text):
                    n += 1
            user_turns = n

    sort_ts = last_ts or meta.get("timestamp", "")
    session_id = meta.get("id", "") or meta.get("session_id", "")
    origin, headless = _origin(meta)
    if not sort_ts or not session_id:
        return None

    usage = None
    if total_usage or peak_context_tokens or latest_context or tool_calls or user_turns or model:
        inp = int((total_usage or {}).get("input_tokens") or 0)
        out = int((total_usage or {}).get("output_tokens") or 0)
        # Codex input totals already include cached reads and writes.
        cached = int((total_usage or {}).get("cached_input_tokens") or 0)
        written = int((total_usage or {}).get("cache_write_input_tokens") or 0)
        usage = {
            "input_tokens": max(0, inp - cached - written),
            "output_tokens": out,
            "cache_read_tokens": cached,
            "cache_creation_tokens": written,
            "tool_calls": tool_calls,
            "user_turns": user_turns,
            "messages": messages,
            "peak_context_tokens": peak_context_tokens,
            "latest_context": latest_context,
            # Compaction is not identified in the records read here, so
            # neither a pending state nor a count is claimed.
            "context_pending": False,
            "compactions": None,
            "latest_cache": latest_cache,
            "duration_s": _duration_s(first_ts, last_ts or sort_ts),
            "model": model,
        }

    return {
        "source": "codex",
        "sort_ts": sort_ts,
        "cwd": meta.get("cwd", ""),
        "session_id": session_id,
        "origin": origin,
        "headless": headless,
        "title": "",
        "first_user": first_user,
        "last_user": last_user,
        "last_assistant": last_assistant,
        "usage": usage,
    }


def collect(limit):
    """Return up to `limit` Codex session entries (mtime-sorted candidates)."""
    return collect_jsonl(CODEX_GLOB, "codex", parse_codex, limit)


def _session_id(record):
    if record.get("type") != "session_meta":
        return ""
    payload = record.get("payload") or {}
    return payload.get("id") or payload.get("session_id") or ""


def _events(records):
    """response_item messages, reasoning summaries and *_call items."""
    for record in records:
        if record.get("type") != "response_item":
            continue
        payload = record.get("payload") or {}
        ptype = payload.get("type") or ""
        ts = record.get("timestamp") or ""
        if ptype == "message" and payload.get("role") in ("user", "assistant"):
            role = payload["role"]
            content_type = "input_text" if role == "user" else "output_text"
            yield {
                "role": role,
                "content": codex_message_text(record, role, content_type) or "",
                "created_at": ts,
            }
        elif ptype == "reasoning":
            summary = "\n".join(
                s.get("text", "")
                for s in payload.get("summary") or []
                if isinstance(s, dict)
            ).strip()
            if summary:
                yield {"role": "assistant", "thinking": summary}
        elif ptype.endswith("_call"):
            yield {"role": "assistant", "tool_calls": 1}


def messages(session_id, page=1, page_size=50, expand=False):
    return file_messages(
        CODEX_GLOB, session_id, _session_id, _events, page, page_size, expand
    )


def delete_session(session_id):
    """Trash the rollout .jsonl whose session_meta carries this id."""
    return delete_file_session(CODEX_GLOB, session_id, _session_id)
