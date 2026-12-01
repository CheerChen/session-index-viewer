import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from siv import pi_models
from siv.sources import claude, codex, pi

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
        self.assertEqual(usage["latest_context"],
                         {"tokens": 73_000, "window": 272_000, "window_source": "recorded"})
        self.assertEqual(usage["input_tokens"], 100_000)
        self.assertEqual(usage["cache_read_tokens"], 800_000)
        self.assertEqual(usage["cache_creation_tokens"], 100_000)
        self.assertEqual(usage["output_tokens"], 246)

    def test_missing_window_does_not_reuse_an_earlier_window(self):
        usage = codex.parse_codex([
            codex_header(), codex_count(78_000, 400_000), codex_count(73_000),
        ])["usage"]
        self.assertEqual(usage["latest_context"],
                         {"tokens": 73_000, "window": None, "window_source": None})
        self.assertEqual(usage["peak_context_tokens"], 78_000)

    def test_latest_cache_uses_only_the_last_turn(self):
        row = codex_count(73_000, 272_000)
        row["payload"]["info"]["last_token_usage"].update(input_tokens=72_000, cached_input_tokens=71_500)
        usage = codex.parse_codex([codex_header(), row])["usage"]
        self.assertEqual(usage["latest_cache"], {"percent": 99.3, "before_compaction": False})
        self.assertIsNone(usage["compactions"])

    def test_missing_single_turn_does_not_fall_back_to_lifetime(self):
        usage = codex.parse_codex([codex_header(), codex_count()])["usage"]
        self.assertEqual(usage["peak_context_tokens"], 0)
        self.assertIsNone(usage["latest_context"])


def pi_entry(entry_id, parent_id, **fields):
    return {"id": entry_id, "parentId": parent_id, "timestamp": TS, **fields}


def pi_turn(entry_id, parent_id, tokens, *, provider="demo-provider", model="demo-model",
            stop="stop", cache_read=None):
    cache_read = tokens - 10 if cache_read is None else cache_read
    return pi_entry(entry_id, parent_id, type="message", message={
        "role": "assistant", "provider": provider, "model": model, "stopReason": stop,
        "content": [{"type": "text", "text": "Demo response"}],
        "usage": {"input": tokens - cache_read, "output": 0, "cacheRead": cache_read,
                  "cacheWrite": 0, "totalTokens": tokens},
    })


class PiContextStatusTests(unittest.TestCase):
    def test_latest_measured_turn_and_cache_reuse(self):
        usage = pi.parse_pi([
            pi_header("ready"),
            pi_turn("a", None, 200_000),
            pi_turn("b", "a", 147_500, cache_read=146_467),
            pi_turn("c", "b", 999_999, stop="aborted"),
        ])["usage"]
        self.assertEqual(usage["latest_context"],
                         {"tokens": 147_500, "window": None, "window_source": None})
        self.assertFalse(usage["context_pending"])
        self.assertEqual(usage["latest_cache"], {"percent": 99.3, "before_compaction": False})
        self.assertEqual(usage["compactions"], {"total": 0, "auto": None})
        self.assertEqual(usage["model_ref"], {"provider": "demo-provider", "model": "demo-model"})

    def test_compaction_without_new_turn_is_pending(self):
        usage = pi.parse_pi([
            pi_header("pending"),
            pi_turn("a", None, 400_000),
            pi_entry("k", "a", type="compaction", summary="demo", firstKeptEntryId="a"),
        ])["usage"]
        self.assertIsNone(usage["latest_context"])
        self.assertTrue(usage["context_pending"])
        self.assertEqual(usage["compactions"]["total"], 1)
        self.assertTrue(usage["latest_cache"]["before_compaction"])

    def test_only_the_active_branch_counts(self):
        usage = pi.parse_pi([
            pi_header("branches"),
            pi_turn("a", None, 100_000),
            pi_entry("k", "a", type="compaction", summary="demo", firstKeptEntryId="a"),
            pi_turn("b", "k", 20_000),
            pi_turn("c", "a", 120_000, provider="other-provider"),  # leaf: abandons k and b
        ])["usage"]
        self.assertEqual(usage["latest_context"]["tokens"], 120_000)
        self.assertEqual(usage["compactions"]["total"], 0)
        self.assertEqual(usage["model_ref"]["provider"], "other-provider")

    def test_window_comes_only_from_an_exact_model_table_match(self):
        usage = pi.parse_pi([pi_header("w"), pi_turn("a", None, 147_500)])["usage"]
        with patch.object(pi_models, "table", return_value={("demo-provider", "demo-model"): 500_000}):
            resolved = pi_models.with_window(usage)
        self.assertEqual(resolved["latest_context"],
                         {"tokens": 147_500, "window": 500_000, "window_source": "pi_config"})
        self.assertIsNone(usage["latest_context"]["window"])  # cached entry untouched
        with patch.object(pi_models, "table", return_value={("another-provider", "demo-model"): 500_000}):
            self.assertIsNone(pi_models.with_window(usage)["latest_context"]["window"])
        with patch.object(pi_models, "table", return_value={}):
            self.assertIsNone(pi_models.with_window(usage)["latest_context"]["window"])

    def test_missing_pi_degrades_to_an_empty_table(self):
        with patch.object(pi_models, "_pi_command", return_value=None), \
             patch.object(pi_models, "_table", None):
            self.assertEqual(pi_models.table(), {})


def claude_reply(inp, cache_read, cache_write=0):
    return {"type": "assistant", "sessionId": "claude-demo", "cwd": "/demo", "timestamp": TS,
            "message": {"model": "demo-model", "content": [{"type": "text", "text": "Demo response"}],
                        "usage": {"input_tokens": inp, "output_tokens": 10,
                                  "cache_read_input_tokens": cache_read,
                                  "cache_creation_input_tokens": cache_write}}}


def claude_boundary(trigger):
    return {"type": "system", "subtype": "compact_boundary", "sessionId": "claude-demo",
            "timestamp": TS, "compactMetadata": {"trigger": trigger}}


class ClaudeContextStatusTests(unittest.TestCase):
    def test_compaction_triggers_and_latest_turn(self):
        usage = claude.parse_claude([
            claude_reply(100, 900_000), claude_boundary("auto"), claude_boundary("manual"),
            claude_reply(500, 9_000, 500),
        ])["usage"]
        self.assertEqual(usage["compactions"], {"total": 2, "auto": 1})
        self.assertFalse(usage["context_pending"])
        self.assertEqual(usage["latest_context"], {"tokens": 10_000, "window": None, "window_source": None})
        self.assertEqual(usage["latest_cache"], {"percent": 90.0, "before_compaction": False})

    def test_unknown_trigger_hides_the_automatic_count(self):
        usage = claude.parse_claude([
            claude_reply(100, 900), claude_boundary("auto"), claude_boundary(None), claude_boundary("auto"),
        ])["usage"]
        self.assertEqual(usage["compactions"], {"total": 3, "auto": None})
        self.assertTrue(usage["context_pending"])
        self.assertIsNone(usage["latest_context"])
        self.assertTrue(usage["latest_cache"]["before_compaction"])
