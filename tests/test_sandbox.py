"""Offline checks with a stateful CLI double. No guest argv is executed on the host."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sandbox import (
    DockerRunner, SandboxCleanupError, SandboxConfig, SandboxError, SandboxMount, SandboxNetwork, SbxSession,
)


_CLIENT = r'''
import json, os, sys, time
from pathlib import Path

assert "WI_TEST_API_KEY" not in os.environ
root = Path(__file__).parent
state = root / "state.json"
args = sys.argv[1:]
with (root / "calls").open("a") as f:
    print(json.dumps(args), file=f)

def option(key):
    return args[args.index(key) + 1]

action = args[0]
if action == "ls":
    print(json.dumps([json.loads(state.read_text())] if state.exists() else []))
elif action == "create":
    if (root / "pending").exists():
        time.sleep(30)
    if "--template" in args:
        primary, *extra = args[args.index("codex")+1:-1]
        row = dict(name=option("--name"), agent="codex", status="running", id="vm-id",
                   cpus=int(option("--cpus")), memory_mib=int(option("--memory")[:-1]),
                   mounts=[primary+":"+primary, *extra])
        state.write_text(json.dumps(row))
    else:
        state.write_text("a"*64)
        print("bad-id" if (root / "bad-id").exists() else state.read_text())
elif action == "ps":
    if state.exists():
        print(state.read_text())
elif action == "stop":
    row = json.loads(state.read_text())
    row["status"] = "stopped"
    state.write_text(json.dumps(row))
elif action == "rm":
    if (root / "busy").exists():
        sys.exit("resource busy")
    state.unlink()
elif action == "policy":
    if (root / "denied").exists():
        sys.exit("policy rejected")
elif action in ("exec", "start"):
    assert state.exists()
    print("ready", flush=True)
    if (root / "sleep").exists():
        time.sleep(30)
    if (root / "flood").exists():
        sys.stderr.write("z" * 8_000_001)
    else:
        sys.stderr.write("warning\n")
    sys.stdout.write(sys.stdin.read())
    sys.exit(7)
else:
    sys.exit("unknown action")
'''


class SandboxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wi cli ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.work = self.root / "copy"
        (self.work / "sim").mkdir(parents=True)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.state = self.root / "state.json"
        cli = self.root / "client"
        cli.write_text(f"#!{sys.executable}\n" + _CLIENT)
        cli.chmod(0o700)
        self.cli = str(cli)
        self.docker_spec = SandboxConfig(backend="docker", image="replay:test").build_spec(
            workspace_id="replay", primary_workspace=self.work)
        self.docker = DockerRunner(self.docker_spec, executable=self.cli)

    def session(self, **settings):
        spec = SandboxConfig(backend="sbx", image="agent:test", **settings).build_spec(
            workspace_id="phase-a", primary_workspace=self.work,
            mounts=[SandboxMount(host_path=self.inputs, guest_path="/ref")])
        return SbxSession(spec, executable=self.cli)

    def calls(self, action):
        calls = (self.root / "calls").read_text().splitlines()
        return [args for args in map(json.loads, calls) if args[0] == action]

    @patch.dict(os.environ, WI_TEST_API_KEY="host-only")
    def test_docker_grants_capture_and_fresh_container_per_run(self):
        for _ in range(2):
            lines = []
            result = self.docker.run(["python3", "-B", "test file.py"], cwd=self.work / "sim",
                                     timeout_s=5, stdin="中文", on_output=lambda *pair: lines.append(pair))
            self.assertEqual((result.returncode, result.stdout, result.stderr), (7, "ready\n中文", "warning\n"))
            self.assertIn(("stdout", "中文"), lines)
            self.assertIn(("stderr", "warning\n"), lines)
            self.assertFalse(self.state.exists())
        one, two = self.calls("create")
        self.assertNotEqual(one[one.index("--name")+1], two[two.index("--name")+1])
        for key, value in {
            "--network": "none", "--pull": "never", "--cpus": "2", "--memory": "4096m",
            "--pids-limit": "256", "--cap-drop": "ALL", "--security-opt": "no-new-privileges",
            "--workdir": "/workspace/sim", "--entrypoint": "python3",
        }.items():
            self.assertEqual(one[one.index(key)+1], value)
        self.assertIn("--read-only", one)
        self.assertIn("OPENBLAS_NUM_THREADS=1", one)
        self.assertEqual(one.count("--mount"), 1)
        self.assertIn(f"src={self.work},dst=/workspace", one[one.index("--mount")+1])
        self.assertEqual(one[-3:], ["replay:test", "-B", "test file.py"])
        self.assertEqual(self.calls("rm"), [["rm", "--force", "--volumes", "a"*64]] * 2)

    def test_timeout_preserves_partial_output_and_removes_container(self):
        (self.root / "sleep").touch()
        with self.assertRaises(SandboxError) as caught:
            self.docker.run(["sleep"], timeout_s=0.5, stdin="x"*500_000)
        self.assertEqual(caught.exception.kind, "timeout")
        self.assertEqual(caught.exception.result.stdout, "ready\n")
        self.assertFalse(self.state.exists())

    def test_callback_error_still_reaps_the_container(self):
        def broken_log(stream, line):
            raise OSError("log full")

        (self.root / "sleep").touch()
        with self.assertRaisesRegex(SandboxError, "log full") as caught:
            self.docker.run(["test"], timeout_s=5, on_output=broken_log)
        self.assertEqual(caught.exception.kind, "io_error")
        self.assertEqual(caught.exception.result.stdout, "ready\n")
        self.assertFalse(self.state.exists())

    def test_output_limit_applies_before_a_newline(self):
        (self.root / "flood").touch()
        with self.assertRaises(SandboxError) as caught:
            self.docker.run(["flood"], timeout_s=5)
        self.assertEqual(caught.exception.kind, "output_limit")
        self.assertEqual(len(caught.exception.result.stderr), 8_000_000)
        self.assertFalse(self.state.exists())

    def test_no_launch_or_fallback_for_invalid_or_cancelled_commands(self):
        for argv in ("echo shell", [], ["--privileged"], ["echo", "bad\0"]):
            with self.assertRaises(ValueError):
                self.docker.run(argv, timeout_s=1)
        with self.assertRaises(ValueError):
            self.docker.run(["echo"], timeout_s=float("nan"))
        with self.assertRaises(ValueError):
            self.docker.run(["echo"], timeout_s=1, cwd=self.inputs)
        with self.assertRaises(SandboxError) as caught:
            self.docker.run(["echo"], timeout_s=1, cancelled=lambda: True)
        self.assertEqual(caught.exception.kind, "cancelled")
        with self.assertRaises(SandboxError) as caught:
            DockerRunner(self.docker_spec, executable=str(self.root / "absent")).run(["echo"], timeout_s=1)
        self.assertEqual(caught.exception.kind, "launch")
        self.assertFalse((self.root / "calls").exists())

    def test_invalid_create_id_only_cleans_up_by_unique_label(self):
        (self.root / "bad-id").touch()
        with self.assertRaises(SandboxError) as caught:
            self.docker.run(["echo"], timeout_s=5)
        self.assertEqual(caught.exception.kind, "identity")
        self.assertFalse(self.calls("start"))
        create, = self.calls("create")
        self.assertIn("label=" + create[create.index("--label")+1], self.calls("ps")[0])
        self.assertFalse(self.state.exists())

    def test_interrupted_creation_reports_uncertainty_with_a_resource_name(self):
        (self.root / "pending").touch()
        runner = DockerRunner(self.docker_spec, executable=self.cli, lifecycle_timeout_s=0.5)
        with self.assertRaisesRegex(SandboxCleanupError, "pending") as docker:
            runner.run(["test"], timeout_s=1)
        self.assertIn(docker.exception.name, self.calls("create")[0])
        session = SbxSession(self.session().spec, executable=self.cli, lifecycle_timeout_s=0.5)
        with self.assertRaisesRegex(SandboxCleanupError, "pending") as sbx, session:
            self.fail("entered an unconfirmed session")
        self.assertEqual(sbx.exception.name, session.name)
        self.assertFalse(self.calls("rm"))

    @patch.dict(os.environ, WI_TEST_API_KEY="host-only")
    def test_sbx_session_reuses_validated_grants(self):
        with self.session() as session:
            for _ in range(2):
                result = session.run(["test", "--flag"], cwd=self.work / "sim", env={"X": "a b"},
                                     stdin="message", timeout_s=5)
                self.assertEqual(result.stdout, "ready\nmessage")
                session.stop()
            with self.assertRaises(ValueError):
                session.run(["test"], timeout_s=5, env={"UNSET=": ""})
        create, = self.calls("create")
        self.assertEqual(create[create.index("--deny-network")+1], "**")
        self.assertIn(str(self.work), create)
        self.assertIn(f"{self.work}:/workspace", create)
        self.assertIn(f"{self.inputs}:/ref:ro", create)
        for cmd in self.calls("exec"):
            self.assertIn("X=a b", cmd)
            self.assertIn("/workspace/sim", cmd)
            self.assertEqual(cmd[-3:], [session.name, "test", "--flag"])
        self.assertEqual(len(self.calls("rm")), 1)
        self.assertFalse(self.state.exists())
        with self.assertRaises(SandboxError):
            session.run(["test"], timeout_s=1)

    def test_sbx_network_policy_is_local_and_failure_aborts_creation(self):
        (self.root / "denied").touch()
        policy = SandboxNetwork(mode="policy", allow_hosts=("model.example",), deny_hosts=("other.example",))
        session = self.session(network=policy)
        with self.assertRaisesRegex(SandboxError, "policy rejected"), session:
            self.fail("unconfigured VM must not run")
        self.assertIn("other.example", self.calls("create")[0])
        self.assertEqual(self.calls("policy")[0][1:6],
                         ["allow", "network", "--sandbox", session.name, "model.example"])
        self.assertFalse(self.state.exists())

    def test_cancellation_closes_vm_before_returning_control(self):
        (self.root / "sleep").touch()
        lines = []
        with self.session() as session:
            with self.assertRaises(SandboxError) as caught:
                session.run(["block"], timeout_s=5, cancelled=lambda: bool(lines),
                            on_output=lambda *pair: lines.append(pair))
            self.assertEqual(caught.exception.kind, "cancelled")
            self.assertEqual(lines, [("stdout", "ready\n")])
            self.assertFalse(self.state.exists())
        self.assertEqual(len(self.calls("rm")), 1)

    def test_changed_identity_never_runs_or_removes_a_replacement(self):
        with self.assertRaises(SandboxCleanupError) as caught:
            with self.session() as session:
                row = json.loads(self.state.read_text())
                self.state.write_text(json.dumps(dict(row, id="replacement")))
                with self.assertRaisesRegex(SandboxError, "replaced"):
                    session.run(["test"], timeout_s=5)
        self.assertEqual(caught.exception.name, session.name)
        self.assertFalse(self.calls("exec"))
        self.assertFalse(self.calls("rm"))

    def test_changed_grants_abort_execution_but_owned_id_can_be_removed(self):
        with self.session() as session:
            row = json.loads(self.state.read_text())
            row["mounts"][-1] = row["mounts"][-1].removesuffix(":ro")
            self.state.write_text(json.dumps(row))
            with self.assertRaisesRegex(SandboxError, "mounts"):
                session.run(["test"], timeout_s=5)
        self.assertFalse(self.calls("exec"))
        self.assertFalse(self.state.exists())

    def test_cleanup_failure_reports_name_and_can_be_retried(self):
        session = self.session()
        with self.assertRaisesRegex(SandboxCleanupError, "resource busy") as caught, session:
            (self.root / "busy").touch()
        self.assertEqual(caught.exception.name, session.name)
        (self.root / "busy").unlink()
        session.close()
        self.assertFalse(self.state.exists())

    def test_paths_are_rechecked_after_spec_creation(self):
        session = self.session()
        (self.work / "sim" / "late").symlink_to(self.inputs)
        with self.assertRaises(ValueError), session:
            self.fail("mounted an unsafe directory")
        with self.assertRaises(ValueError):
            self.docker.run(["echo"], timeout_s=1)
        self.assertFalse((self.root / "calls").exists())
