import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from siv.sources import codex, pi

TS = "2026-01-01T00:00:00Z"


def pi_header(session_id, parent=None):
    return {"type": "session", "id": session_id, "timestamp": TS, "cwd": "/demo",
            **({"parentSession": parent} if parent else {})}


def pi_reply(entry_id, *, input_tokens=100, cache_read=800, cache_write=100,
             output=246, reasoning=19):
    return {"type": "message", "id": entry_id, "timestamp": TS, "message": {
        "role": "assistant", "model": "demo-model",
        "content": [{"type": "text", "text": "Demo response"}],
        "usage": {"input": input_tokens, "output": output, "reasoning": reasoning,
                  "cacheRead": cache_read, "cacheWrite": cache_write,
                  "totalTokens": input_tokens + output + cache_read + cache_write},
    }}


def codex_header(session_id="codex-demo"):
    return {"type": "session_meta", "timestamp": TS,
            "payload": {"id": session_id, "timestamp": TS, "cwd": "/demo"}}


def codex_count(last=None, window=None):
    return {"type": "event_msg", "timestamp": TS, "payload": {
        "type": "token_count", "info": {
            "last_token_usage": {"total_tokens": last} if last is not None else None,
            "model_context_window": window,
            "total_token_usage": {"input_tokens": 1_000_000, "cached_input_tokens": 800_000,
                                  "cache_write_input_tokens": 100_000, "output_tokens": 246,
                                  "reasoning_output_tokens": 19, "total_tokens": 1_000_246},
        },
    }}


def write_log(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


class PiUsageTests(unittest.TestCase):
    def test_regular_session_does_not_add_reasoning_to_output(self):
        usage = pi.parse_pi([pi_header("regular"), pi_reply("a")])["usage"]
        self.assertEqual(usage["token_scope"], "session")
        self.assertEqual(usage["output_tokens"], 246)

    def test_fork_counts_only_new_requests_and_keeps_peak(self):
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp) / "parent" / "parent.jsonl"
            a, b = pi_reply("a", input_tokens=5000), pi_reply("b")
            write_log(parent, [pi_header("parent"), a, b])
            fork = pi_header("child", "/other-machine/sessions/parent/parent.jsonl")
            with patch.object(pi, "PI_GLOB", f"{temp}/*/*.jsonl"):
                child = pi.parse_pi([fork, a, b, pi_reply("c")])["usage"]
                empty = pi.parse_pi([fork, a, b])["usage"]
                original = pi.parse_pi([pi_header("parent"), a, b])["usage"]
            self.assertEqual(child["token_scope"], "branch")
            self.assertEqual(child["input_tokens"], 100)
            self.assertEqual(child["output_tokens"], 246)
            self.assertEqual(child["cache_read_tokens"], 800)
            self.assertEqual(child["cache_creation_tokens"], 100)
            self.assertEqual(child["peak_context_tokens"], a["message"]["usage"]["totalTokens"])
            self.assertEqual(original["output_tokens"] + child["output_tokens"], 3 * 246)
            self.assertEqual(empty["token_scope"], "branch")
            self.assertEqual(empty["output_tokens"], 0)

    def test_parent_availability_invalidates_cached_child(self):
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp) / "parent" / "parent.jsonl"
            child = Path(temp) / "child" / "child.jsonl"
            a = pi_reply("a")
            write_log(child, [pi_header("child", str(parent)), a, pi_reply("b")])
            with patch.object(pi, "PI_GLOB", f"{temp}/*/*.jsonl"):
                unknown = pi.cached_pi_entry(str(child))["usage"]
                self.assertEqual(unknown["token_scope"], "unknown")
                self.assertIsNone(unknown["output_tokens"])
                self.assertGreater(unknown["peak_context_tokens"], 0)
                write_log(parent, [pi_header("parent"), a])
                self.assertEqual(pi.cached_pi_entry(str(child))["usage"]["output_tokens"], 246)
                write_log(parent, [pi_header("parent"), pi_reply("a", output=999)])
                self.assertEqual(pi.cached_pi_entry(str(child))["usage"]["token_scope"], "unknown")
                parent.unlink()
                self.assertEqual(pi.cached_pi_entry(str(child))["usage"]["token_scope"], "unknown")


class CodexUsageTests(unittest.TestCase):
    def test_peak_ignores_lifetime_and_latest_pair_uses_its_own_window(self):
        usage = codex.parse_codex([
            codex_header(), codex_count(78_000, 400_000), codex_count(73_000, 272_000),
        ])["usage"]
        self.assertEqual(usage["peak_context_tokens"], 78_000)
        self.assertEqual(usage["latest_context"], {"tokens": 73_000, "window": 272_000})
        self.assertEqual(usage["input_tokens"], 100_000)
        self.assertEqual(usage["cache_read_tokens"], 800_000)
        self.assertEqual(usage["cache_creation_tokens"], 100_000)
        self.assertEqual(usage["output_tokens"], 246)

    def test_missing_window_does_not_reuse_an_earlier_window(self):
        usage = codex.parse_codex([
            codex_header(), codex_count(78_000, 400_000), codex_count(73_000),
        ])["usage"]
        self.assertIsNone(usage["latest_context"])
        self.assertEqual(usage["peak_context_tokens"], 78_000)

    def test_missing_single_turn_does_not_fall_back_to_lifetime(self):
        usage = codex.parse_codex([codex_header(), codex_count()])["usage"]
        self.assertEqual(usage["peak_context_tokens"], 0)
        self.assertIsNone(usage["latest_context"])
