"""End-to-end parameter passing without calling a model."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from config_loader import config_loader, load_codex_config, load_config
from runtime.codex_runner import CodexRunConfig, CodexRunError, run_codex


class CodexConfigTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="codex project ")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.workspace = root / "work area"
        self.workspace.mkdir()
        self.config = root / "configs/wiscientist/codex.yaml"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(
            "model: example-model\nreasoning_effort: high\ntimeout_seconds: 3\nnetwork: true\n"
        )
        self.enterContext(patch.object(config_loader, "_PACKAGE_ROOT", root / "modules/wiscientist"))

    def test_yaml_loader_is_independent_of_codex_fields(self):
        custom = self.workspace / "settings.yaml"
        custom.write_text("limits:\n  cpu: 2\n  network: false\n")
        self.assertEqual(load_config(custom), {"limits": {"cpu": 2, "network": False}})
        with self.assertRaisesRegex(ValueError, "unknown Codex settings: limits"):
            load_codex_config(custom)

    def test_codex_loader_preserves_runner_api(self):
        config = load_codex_config(self.config, reasoning_effort="low")
        self.assertIsInstance(config, CodexRunConfig)
        self.assertEqual(config, CodexRunConfig.from_yaml(reasoning_effort="low"))
        self.assertEqual(config.reasoning_effort, "low")
        self.assertEqual(load_codex_config().reasoning_effort, "high")

    def test_defaults_and_one_off_overrides(self):
        config = load_codex_config(network=False, timeout_seconds=None)
        self.assertEqual(config.model, "example-model")
        self.assertEqual(config.reasoning_effort, "high")
        self.assertIsNone(config.timeout_seconds)
        self.assertNotIn("--search", config.build_command(self.workspace))
        self.assertIn("sandbox_workspace_write.network_access=false", config.build_command(self.workspace))
        self.assertTrue(CodexRunConfig.from_yaml().network)

    def test_explicit_path_and_invalid_settings(self):
        alternate = self.workspace / "custom.yaml"
        with self.assertRaises(FileNotFoundError):
            CodexRunConfig.from_yaml(alternate)
        for data in ("", "[1, 2]", "model: [", "timeot_seconds: 3", 'network: "false"',
                     "command: codex", "timeout_seconds: -1", "reasoning_effort: typo"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "custom.yaml"):
                alternate.write_text(data)
                CodexRunConfig.from_yaml(alternate)

    def test_standalone_checkout_preserves_defaults(self):
        with patch.object(config_loader, "_PACKAGE_ROOT", self.workspace):
            self.assertEqual(CodexRunConfig.from_yaml(), CodexRunConfig())

    @unittest.skipUnless(os.name == "posix", "local runner requires POSIX")
    def test_default_file_reaches_cli_from_another_workdir(self):
        # Only the fake CLI is on PATH. The child has a decoy config of its own.
        fake = self.workspace / "codex"
        fake.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "data = {'args': sys.argv[1:], 'prompt': sys.stdin.read()}\n"
            "item = {'type': 'agent_message', 'text': json.dumps(data)}\n"
            "print(json.dumps({'type': 'item.completed', 'item': item}))\n"
            "print(json.dumps({'type': 'turn.completed'}))\n"
        )
        fake.chmod(0o700)
        decoy = self.workspace / "configs/wiscientist/codex.yaml"
        decoy.parent.mkdir(parents=True)
        decoy.write_text("model: wrong-model\n")
        result = run_codex("测试输入", cwd=self.workspace, env={"PATH": str(self.workspace)},
                           on_output=lambda *_: None)
        received = json.loads(result.result_text)
        args = received["args"]
        self.assertEqual(received["prompt"], "测试输入")
        self.assertEqual(args[args.index("-C") + 1], str(self.workspace))
        self.assertEqual(args[args.index("-m") + 1], "example-model")
        self.assertIn('model_reasoning_effort="high"', args)
        self.assertIn("sandbox_workspace_write.network_access=true", args)
        self.assertIn("--search", args)

    @unittest.skipUnless(os.name == "posix", "local runner requires POSIX")
    def test_custom_yaml_command_and_deadline(self):
        script = self.workspace / "slow.py"
        script.write_text("import time\nprint('started', flush=True)\ntime.sleep(5)\n")
        alternate = self.workspace / "alternate.yaml"
        command = [sys.executable, str(script), "exec", "--json", "-"]
        alternate.write_text(f"timeout_seconds: 0.4\ncommand: {json.dumps(command)}\n")
        with self.assertRaises(CodexRunError) as error:
            run_codex("test", cwd=self.workspace, config=alternate, on_output=lambda *_: None)
        self.assertEqual(error.exception.kind, "timeout")
        self.assertEqual(list(error.exception.result.argv), command)
        self.assertEqual(error.exception.result.stdout, "started\n")
        self.assertLess(error.exception.result.elapsed_s, 2)
