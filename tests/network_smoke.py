"""Opt-in HTTPS check through sbx and the Codex workspace, without a model call."""
import json
import tempfile
import unittest
from pathlib import Path

from config_loader import load_codex_config, load_sandbox_config
from runtime.linux import PYTHON
from sandbox import SbxSession


_PROBE = """
import json, urllib.request
request = urllib.request.Request("https://api.crossref.org/works?rows=0",
                                 headers={"User-Agent": "WiScientist-connectivity/1.0"})
with urllib.request.urlopen(request, timeout=20) as response:
    print(json.dumps([response.status, json.load(response)["status"]]))
"""


class NetworkSmoke(unittest.TestCase):
    def test_crossref_from_codex_workspace(self):
        sandbox = load_sandbox_config()
        argv = load_codex_config().build_command(sandbox.guest_workspace)
        self.assertIn("--search", argv)
        network = "sandbox_workspace_write.network_access=true"
        self.assertIn(network, argv)
        mode = argv[argv.index("-s") + 1]
        self.assertEqual(mode, "workspace-write")
        # The sandbox subcommand takes sandbox_mode through -c instead of exec's -s.
        probe = [argv[0], "sandbox", "-c", f"sandbox_mode={json.dumps(mode)}", "-c", network,
                 "--", PYTHON, "-B", "-c", _PROBE]
        with tempfile.TemporaryDirectory(prefix="wi-net-") as tmp:
            spec = sandbox.build_spec(workspace_id="network-check", primary_workspace=Path(tmp).resolve())
            with SbxSession(spec) as session:
                parsed = session.run([*argv[:-1], "--help"], timeout_s=30)
                self.assertEqual(parsed.returncode, 0, parsed.stderr)
                result = session.run(probe, timeout_s=35)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), [200, "ok"])
