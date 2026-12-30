"""Check shipped Linux settings without starting guests or calling a model."""
import hashlib
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

from config_loader import load_codex_config, load_sandbox_config
from runtime.linux import runtime_record


class StandaloneTests(unittest.TestCase):
    def test_checkout_owns_configuration_and_lock(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            Path("configs").mkdir()
            for name in ("codex.yaml", "sandbox.yaml"):
                Path("configs", name).write_text("unexpected: decoy")
            config = load_codex_config()
            sandbox = load_sandbox_config()
            record = runtime_record()
            self.assertEqual(config.build_command(sandbox.guest_workspace)[0], "codex")
            self.assertEqual(load_sandbox_config(backend="docker").network.mode, "none")
            self.assertEqual(record["images"], {
                "docker": "wiscientist-evidence:local", "sbx": "wiscientist-codex:local",
            })
            lock = (root / "requirements/wiscientist-sandbox.lock").read_bytes()
            self.assertEqual(record["requirements_sha256"], hashlib.sha256(lock).hexdigest())
            self.assertTrue({"cvxpy", "sionna-rt", "numpy"} <= record["packages"].keys())
