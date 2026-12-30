"""Exercise the Linux controller boundaries without Docker or model access."""
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from discovery.discovery import executors
from runtime.codex_runner import CodexRunConfig, CodexRunError, run_codex
from runtime.workspace import PaperWorkspace
from sandbox import SandboxCommandResult, SandboxConfig, SandboxError
from tools import evidence


class LinuxWiringTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run = self.root / "run"
        self.stage = self.root / "stage"
        self.stage.mkdir()
        (self.run / "scratch").mkdir(parents=True)
        (self.run / "TASK.md").write_text("fixed")
        for private in ("ledger.json", "launch.log", "review/paid", ".git/HEAD", ".env", ".executor/token"):
            path = self.run / private
            path.parent.mkdir(exist_ok=True)
            path.write_text("private")
        self.workspace = PaperWorkspace(self.run, self.stage, {"paths": {"TASK.md": None}, "trees": {}})
        self.spec = SandboxConfig(backend="sbx", image="test").build_spec(
            workspace_id="test", primary_workspace=self.stage)

    def test_staged_io_and_usage(self):
        session = Mock()
        session.spec = self.spec
        text = '{"type":"turn.completed","usage":{"output_tokens":3}}\n'

        def execute(argv, **kw):
            self.assertEqual(argv[argv.index("-C") + 1], "/workspace/scratch")
            self.assertNotIn(str(self.stage), repr(argv))
            self.assertEqual(kw["stdin"], "测试")
            self.assertIsNone(kw["timeout_s"])
            self.assertNotIn("HOST_ONLY", kw["env"])
            self.assertNotIn("OPENAI_API_KEY", kw["env"])
            kw["on_output"]("stdout", text)
            return SandboxCommandResult(0, text, "", 0.1)

        session.run.side_effect = execute
        log = self.run / "launch.log"
        with patch.dict(os.environ, HOST_ONLY="private"):
            result = run_codex("测试", cwd=self.stage / "scratch", session=session,
                               config=CodexRunConfig(timeout_seconds=None), log_path=log,
                               env={"OPENAI_API_KEY": "private"}, on_output=Mock())
        self.assertEqual(result.usage["output_tokens"], 3)
        self.assertIn(text, log.read_text())

    def test_partial_failures_never_launch_on_host(self):
        session = Mock()
        session.spec = self.spec
        partial = SandboxCommandResult(-9, '{"type":"thread.started","thread_id":"t"}', "", 1)
        for kind in ("timeout", "cancelled", "cleanup"):
            with self.subTest(kind=kind), patch("subprocess.Popen") as launch:
                session.run.side_effect = SandboxError(kind, "interrupted", partial)
                with self.assertRaises(CodexRunError) as raised:
                    run_codex("test", cwd=self.stage, session=session, config=CodexRunConfig())
                self.assertEqual(raised.exception.kind, kind)
                if kind != "cleanup":
                    self.assertEqual(raised.exception.result.thread_id, "t")
                launch.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "Linux Discovery only")
    def test_discovery_config_and_permissions(self):
        config = CodexRunConfig(model="from-yaml", network=True)
        guest = SandboxConfig(backend="sbx", image="test", guest_workspace="/research")
        with (patch("config_loader.load_codex_config", return_value=config),
              patch("config_loader.load_sandbox_config", return_value=guest)):
            spec = executors.ExecutorSpec(reasoning_effort="low")
            argv, prompt = executors.build_argv(spec, "read", self.stage)
            self.assertEqual(argv[argv.index("-C") + 1], "/research")
            self.assertEqual(argv[argv.index("-m") + 1], "from-yaml")
            self.assertIn('--search', argv)
            self.assertIn('model_reasoning_effort="low"', argv)
            self.assertEqual(prompt, "read")
            readonly = spec.with_(model="override", network=False, sandbox="read-only")
            argv, _ = executors.build_argv(readonly, "score", self.stage)
            self.assertEqual(argv[argv.index("-s") + 1], "read-only")
            self.assertEqual(argv[argv.index("-m") + 1], "override")
            self.assertIn("sandbox_workspace_write.network_access=false", argv)
            self.assertNotIn("--search", argv)

    def test_publish_rejects_private_and_protected_edits_before_writes(self):
        self.assertEqual({p.name for p in self.stage.iterdir()}, {"scratch", "TASK.md"})
        (self.stage / "out").write_text("new")
        (self.stage / "TASK.md").write_text("other")
        with self.assertRaisesRegex(ValueError, "protected"):
            self.workspace.publish(self.spec)
        self.assertFalse((self.run / "out").exists())
        (self.stage / "TASK.md").write_text("fixed")
        (self.stage / "ledger.json").write_text("bad")
        with self.assertRaises(ValueError):
            self.workspace.publish(self.spec)
        self.assertEqual((self.run / "ledger.json").read_text(), "private")

    def test_request_and_publish_reject_links(self):
        request = self.stage / "scratch/registration_request.json"
        request.symlink_to(self.run / "ledger.json")
        with self.assertRaises(OSError):
            self.workspace.request()
        with self.assertRaises(ValueError):
            self.workspace.publish(self.spec)

    def test_first_registration_order_and_race(self):
        protocol = self.stage / "sim/protocol.json"
        protocol.parent.mkdir()
        protocol.write_bytes(b"one")
        results = self.stage / "results.json"
        results.write_text("{}")
        with self.assertRaisesRegex(ValueError, "after results"):
            self.workspace.stage_registration(b"{}", first=True)
        results.unlink()
        self.workspace.stage_registration(b"{}", first=True)
        expected = {"sim/protocol.json": hashlib.sha256(b"one").hexdigest()}
        self.workspace.verify_registration(expected, first=True)
        protocol.write_bytes(b"two")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.workspace.verify_registration(expected, first=True)
        self.assertEqual((self.run / "sim/protocol.json").read_bytes(), b"one")

    def test_redesign_snapshots_results_and_preserves_controller_receipt(self):
        previous = self.stage / "results.json"
        previous.write_text("previous")
        self.workspace.stage_previous_results()
        (self.stage / "sim").mkdir()
        self.workspace.verify_registration({}, first=False)
        previous.write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.workspace.verify_registration({}, first=False)
        self.assertEqual((self.run / "results.json").read_text(), "previous")
        name = "scratch/registration_receipt.json"
        (self.run / name).write_text("controller")
        self.workspace.receipt()
        self.assertEqual((self.stage / name).read_text(), "controller")
        (self.stage / name).write_text("fake")
        self.workspace.publish(self.spec)
        self.assertEqual((self.run / name).read_text(), "controller")
        self.assertEqual((self.run / "results.json").read_text(), "changed")

    @unittest.skipUnless(sys.platform == "linux", "Linux replay only")
    @patch("runtime.linux.replay")
    def test_replay_retries_only_timeouts(self, replay):
        replay.side_effect = [SandboxError("timeout", "deadline"), SandboxCommandResult(0, "ok", "", 1)]
        args = (self.stage, "/invalid/host/python", ["sim/test.py"], 30)
        self.assertEqual(evidence.isolated_run(*args, retry_timeout=True, remaining_timeout=lambda: 5), "ok")
        replay.assert_called_with(self.stage, ["sim/test.py"], 5)
        replay.side_effect = [SandboxCommandResult(7, "", "solver failed", 1)]
        with self.assertRaisesRegex(evidence.EvidenceError, "solver failed"):
            evidence.isolated_run(*args, retry_timeout=True)
