"""Offline tests. Run from the WiScientist root with python -m unittest discover -s tests."""
import json
import os
import sys
import tempfile
import textwrap
import time
import tomllib
import unittest
from pathlib import Path

from runtime.codex_runner import CodexRunConfig, CodexRunError, CodexRunResult, classify_failure, run_codex


ROOT = Path(__file__).resolve().parents[1]


class CommandTests(unittest.TestCase):
    def test_existing_controller_argv_compatibility(self):
        import wiscientist as controller

        command = controller.load_config()["executors"]["codex"]["command"]
        for network in (False, True):
            for effort in (None, "medium", "high", "max"):
                with self.subTest(network=network, effort=effort):
                    original = controller._format_executor_command(command, ROOT, "prompt", network, False)
                    expected = controller.executor_phase_command(original, {
                        "settings": {"executor": "codex"},
                        "initial_stage": "phase_a_pending",
                        "executor_reasoning_effort_by_phase": {"phase_a": effort},
                    })
                    config = CodexRunConfig(command=command, network=network, reasoning_effort=effort)
                    self.assertEqual(config.build_command(ROOT), expected)

    def test_paper_template(self):
        adapter = tomllib.loads((ROOT / "config.toml").read_text())["executors"]["codex"]
        template = adapter["command"]
        original = template.copy()
        config = CodexRunConfig(command=template, model="test-model", reasoning_effort="high")
        command = config.build_command(ROOT)
        self.assertEqual(command[command.index("-C") + 1], str(ROOT))
        self.assertIn("sandbox_workspace_write.network_access=false", command)
        self.assertNotIn("--search", command)
        self.assertNotIn("--add-dir", command)
        self.assertEqual(command.count("-m"), 1)
        self.assertEqual(command[command.index("-m") + 1], "test-model")
        self.assertEqual([x for x in command if x.startswith("model_reasoning_effort=")],
                         ['model_reasoning_effort="high"'])
        self.assertEqual(template, original)
        inherited = CodexRunConfig(command=template, network=True).build_command(ROOT)
        self.assertIn("--search", inherited)
        self.assertIn("sandbox_workspace_write.network_access=true", inherited)
        self.assertIn(template[template.index("-m") + 1], inherited)

    def test_override_only_global_settings(self):
        tail = ["exec", "--json", "--config", "model_reasoning_effort=low", "-"]
        config = CodexRunConfig(
            model="new", reasoning_effort="medium",
            command=["codex", "--model=old", "--config=model_reasoning_effort=low",
                     "--config", "other=true", *tail],
        )
        self.assertEqual(config.build_command(ROOT), [
            "codex", "--config", "other=true", "-m", "new", "-c",
            'model_reasoning_effort="medium"', *tail,
        ])

    def test_invalid_inputs(self):
        for invalid in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(timeout=invalid), self.assertRaises(ValueError):
                CodexRunConfig(timeout_seconds=invalid)
        with self.assertRaises(ValueError):
            CodexRunConfig(reasoning_effort="typo")
        with self.assertRaises(ValueError):
            CodexRunConfig(command=["codex", "exec", "--json", "{message}"]).build_command(ROOT)
        with self.assertRaises(ValueError):
            run_codex(" ", cwd=ROOT)

    def test_error_categories(self):
        for kind, message in (
            ("sandbox", "sandbox initialization"), ("authentication", "401 Unauthorized"),
            ("quota", "insufficient_quota"), ("capacity", "overloaded"),
            ("rate_limit", "rate limit"), ("network", "connection refused"), ("unknown", "oops"),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(classify_failure("", message), (kind, message))


@unittest.skipUnless(os.name == "posix", "local runner requires POSIX")
class RunnerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="fake codex ")
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name).resolve()
        self.script = self.cwd / "fake.py"
        self.log = self.cwd / "launch.log"
        self.lines = []

    def invoke(self, body, *, prompt="test", timeout=4, **kwargs):
        self.script.write_text("import json, os, sys, time\nfrom pathlib import Path\n" +
                               textwrap.dedent(body), encoding="utf-8")
        config = CodexRunConfig(
            command=[sys.executable, "-u", str(self.script), "exec", "--json", "-"],
            timeout_seconds=timeout,
        )
        kwargs.setdefault("on_output", lambda name, line: self.lines.append((name, line)))
        return run_codex(prompt, cwd=self.cwd, config=config, **kwargs)

    def test_prompt_streaming_log_and_events(self):
        prompt = "中文 $(ignored)\n--model=not-a-flag"
        env = {"OPENAI_API_KEY": "secret", "TEST_VALUE": "ok"}
        result = self.invoke("""
            assert 'OPENAI_API_KEY' not in os.environ and os.environ['TEST_VALUE'] == 'ok'
            prompt = sys.stdin.read()
            print(json.dumps({'type':'thread.started', 'thread_id':'t1'}))
            print('diagnostic', file=sys.stderr)
            while not Path('launch.log').exists() or '[stderr] diagnostic' not in Path('launch.log').read_text():
                time.sleep(0.01)
            print('not-json')
            print(json.dumps({'type':'error', 'message':'transient network error'}))
            print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'draft'}}))
            print(json.dumps({'type':'turn.completed','usage':{'input_tokens':7,'output_tokens':3,'cached_input_tokens':2}}))
            print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':prompt}}))
            print(json.dumps({'type':'turn.completed','usage':{'input_token_count':9,'output_tokens':5,'cached_tokens':1}}))
            print(json.dumps({'type':'item.completed','item':{'type':'command_execution','usage':{'input_tokens':999}}}), end='')
            print('tail', end='', file=sys.stderr)
        """, prompt=prompt, env=env, log_path=self.log)
        self.assertIsInstance(result, CodexRunResult)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.thread_id, "t1")
        self.assertEqual(result.terminal_event, "turn.completed")
        self.assertEqual(result.result_text, prompt)
        self.assertNotIn(prompt, result.argv)
        self.assertEqual(result.malformed_event_lines, 1)
        self.assertEqual(result.usage["input_tokens"], 16)
        self.assertEqual(result.usage["output_tokens"], 8)
        self.assertEqual(result.usage["cached_input_tokens"], 3)
        self.assertIsNone(result.usage["cost_usd"])
        self.assertEqual(result.stderr, "diagnostic\ntail")
        self.assertEqual(result.stdout, "".join(line for name, line in self.lines if name == "stdout"))
        self.assertIn("[stdout] not-json", self.log.read_text())
        self.assertIn("OPENAI_API_KEY", env)

    def test_simultaneous_large_pipes(self):
        result = self.invoke("""
            print('错' * 200000, file=sys.stderr)
            print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'文' * 200000}}, ensure_ascii=False))
            assert sys.stdin.read() == '长' * 200000
            print('{"type":"turn.completed"}', end='')
        """, prompt="长" * 200000)
        self.assertEqual(result.result_text, "文" * 200000)
        self.assertEqual(result.stderr, "错" * 200000 + "\n")
        self.assertIsNone(result.usage["input_tokens"])

    def test_nonzero_exit_ignores_nested_tool_errors(self):
        with self.assertRaises(CodexRunError) as error:
            self.invoke("""
                print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'401 unauthorized'}}))
                print(json.dumps({'type':'error','message':'model at capacity'}))
                sys.exit(9)
            """, prompt="p" * 500000)
        self.assertEqual(error.exception.kind, "capacity")
        self.assertEqual(error.exception.result.returncode, 9)

    def test_failed_or_missing_terminal_event(self):
        for event, expected in (
            ({"type": "turn.failed", "error": {"message": "quota exceeded"}}, "quota"),
            ({"type": "error", "message": "connection refused"}, "network"),
            ({"type": "turn.started"}, "incomplete_turn"),
        ):
            with self.subTest(event=event), self.assertRaises(CodexRunError) as error:
                self.invoke(f"print({json.dumps(event)!r})")
            self.assertEqual(error.exception.kind, expected)
            self.assertEqual(error.exception.result.returncode, 0)

    def test_cancel_before_launch_and_while_running(self):
        with self.assertRaises(CodexRunError) as error:
            self.invoke("Path('ran').touch()", cancelled=lambda: True)
        self.assertEqual(error.exception.kind, "cancelled")
        self.assertIsNone(error.exception.result)
        self.assertFalse((self.cwd / "ran").exists())
        with self.assertRaises(CodexRunError) as error:
            self.invoke("""
                print('start')
                time.sleep(5)
            """, cancelled=lambda: bool(self.lines))
        self.assertEqual(error.exception.kind, "cancelled")
        self.assertEqual(error.exception.result.stdout, "start\n")
        self.assertLess(error.exception.result.elapsed_s, 2)

    def test_timeout_during_blocked_stdin_preserves_fragments(self):
        with self.assertRaises(CodexRunError) as error:
            self.invoke("""
                print('partial', file=sys.stderr, end='')
                time.sleep(5)
            """, timeout=0.4, prompt="p" * 1000000)
        self.assertEqual(error.exception.kind, "timeout")
        self.assertEqual(error.exception.result.stderr, "partial")
        self.assertLess(error.exception.result.elapsed_s, 2)

    def test_timeout_after_all_pipes_close(self):
        with self.assertRaises(CodexRunError) as error:
            self.invoke("""
                sys.stdin.read()
                print('{"type":"turn.completed"}')
                os.close(1)
                os.close(2)
                time.sleep(5)
            """, timeout=0.4)
        self.assertEqual(error.exception.kind, "timeout")
        self.assertEqual(error.exception.result.terminal_event, "turn.completed")
        self.assertLess(error.exception.result.elapsed_s, 2)

    def test_timeout_kills_child_even_after_parent_exit(self):
        with self.assertRaises(CodexRunError) as error:
            self.invoke("""
                if os.fork() == 0:
                    print('child started')
                    time.sleep(0.8)
                    Path('survived').touch()
                os._exit(0)
            """, timeout=0.4)
        self.assertEqual(error.exception.kind, "timeout")
        self.assertIn("child started", error.exception.result.stdout)
        time.sleep(0.6)
        self.assertFalse((self.cwd / "survived").exists())

    def test_log_cannot_be_redirected_through_links(self):
        target = self.cwd / "protected"
        target.write_text("original")
        self.log.symlink_to(target)
        with self.assertRaises(CodexRunError) as error:
            self.invoke("print('hello')", log_path=self.log)
        self.assertEqual(error.exception.kind, "io_error")
        self.assertEqual(target.read_text(), "original")

    def test_missing_executable(self):
        config = CodexRunConfig(command=[str(self.cwd / "missing"), "exec", "--json", "-"])
        with self.assertRaises(CodexRunError) as error:
            run_codex("test", cwd=self.cwd, config=config)
        self.assertEqual(error.exception.kind, "launch")
