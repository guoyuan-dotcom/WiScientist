"""Opt-in local integration tests. Run from the WiScientist directory with

    WI_DOCKER_IMAGE=... WI_SBX_IMAGE=... python3 -m unittest tests.sandbox_smoke

Use locally available images containing python3. No model is invoked.
"""
import os
import tempfile
import unittest
from pathlib import Path

from config_loader import load_sandbox_config
from sandbox import DockerRunner, SandboxError, SandboxMount, SbxSession


class LocalSandboxSmoke(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wi-smoke-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.work = self.root / "copy"
        self.work.mkdir()

    @unittest.skipUnless(os.environ.get("WI_DOCKER_IMAGE"), "Select a local Docker image")
    def test_docker(self):
        config = load_sandbox_config(backend="docker", image=os.environ["WI_DOCKER_IMAGE"])
        runner = DockerRunner(config.build_spec(workspace_id="smoke", primary_workspace=self.work))
        program = """
import os, pathlib, sys
assert os.getuid() != 0 and os.environ["OMP_NUM_THREADS"] == "1"
assert os.listdir("/sys/class/net") == ["lo"]
pathlib.Path("aggregated.json").write_text(sys.stdin.read())
print("output")
print("diagnostic", file=sys.stderr)
sys.exit(7)
"""
        result = runner.run(["python3", "-c", program], timeout_s=10, stdin='{"value":1}')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (7, "output\n", "diagnostic\n"))
        self.assertEqual((self.work / "aggregated.json").read_text(), '{"value":1}')
        with self.assertRaises(SandboxError) as caught:
            runner.run(["python3", "-c", "import time; time.sleep(60)"], timeout_s=2)
        self.assertEqual(caught.exception.kind, "timeout")

    @unittest.skipUnless(os.environ.get("WI_SBX_IMAGE"), "Select a local sbx Codex template")
    def test_sbx(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        (inputs / "data").write_text("input")
        scratch = self.work / "scratch"
        scratch.mkdir()
        config = load_sandbox_config(image=os.environ["WI_SBX_IMAGE"],
                                     network={"mode": "none", "allow_hosts": [], "deny_hosts": []})
        self.assertEqual(config.network.mode, "none")
        spec = config.build_spec(workspace_id="smoke", primary_workspace=self.work,
                                 mounts=[SandboxMount(host_path=inputs, guest_path="/ref")])
        program = """
import os, pathlib, sys, time
assert os.environ["WI_EXAMPLE"] == "one two"
data = pathlib.Path("/ref/data")
assert data.read_text() == "input"
try:
    data.write_text("changed")
except OSError:
    pass
else:
    raise AssertionError("expected a read-only reference")
pathlib.Path("request").write_text(sys.stdin.read())
print("ready", flush=True)
while not pathlib.Path("reply").exists():
    time.sleep(0.05)
print(pathlib.Path("reply").read_text(), file=sys.stderr)
sys.exit(9)
"""
        def respond(stream, line):
            if (stream, line) == ("stdout", "ready\n"):
                self.assertEqual((scratch / "request").read_text(), "注册")
                (scratch / "reply").write_text("receipt")

        with SbxSession(spec) as session:
            result = session.run(["python3", "-c", program], timeout_s=20, cwd=scratch, stdin="注册",
                                 env={"WI_EXAMPLE": "one two"}, on_output=respond)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (9, "ready\n", "receipt\n"))
            self.assertEqual((inputs / "data").read_text(), "input")
            session.stop()
            result = session.run(["cat", "scratch/request"], timeout_s=30)
            self.assertEqual((result.returncode, result.stdout), (0, "注册"))
            with self.assertRaises(SandboxError) as caught:
                session.run(["sleep", "60"], timeout_s=2)
            self.assertEqual(caught.exception.kind, "timeout")
