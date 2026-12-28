"""Exercise YAML -> SandboxConfig -> SandboxSpec without a sandbox daemon."""
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from config_loader import SandboxConfig, config_loader, load_sandbox_config
from sandbox import SandboxLimits, SandboxMount, SandboxNetwork, SandboxSpec


class SandboxConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="sandbox config ")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.workspace = root / "copy"
        self.workspace.mkdir()
        self.inputs = root / "inputs"
        self.inputs.mkdir()
        self.source = root / "configs/wiscientist/sandbox.yaml"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("""\
sbx:
  image: codex:test
  guest_workspace: /research
  limits: {cpus: 3, memory_mib: 8192}
  network:
    mode: policy
    allow_hosts: [model.example.org]
docker:
  image: evidence:test
  limits: {cpus: 1, memory_mib: 2048, pids_limit: 64}
  network: {mode: none}
""")
        self.enterContext(patch.object(config_loader, "_PACKAGE_ROOT", root / "modules/wiscientist"))

    def test_sbx_policy_binds_only_caller_supplied_paths(self):
        config = load_sandbox_config()
        self.assertIsInstance(config, SandboxConfig)
        self.assertEqual(config.image, "codex:test")
        self.assertEqual(config.network.allow_hosts, ("model.example.org",))
        reference = SandboxMount(host_path=self.inputs, guest_path="/inputs")
        spec = config.build_spec(workspace_id="paper", primary_workspace=self.workspace,
                                 mounts=[reference])
        self.assertIsInstance(spec, SandboxSpec)
        self.assertEqual(spec.backend, "sbx")
        self.assertEqual(spec.paths.guest_path(self.workspace / "sim"), PurePosixPath("/research/sim"))
        spec.paths.require_read_only([self.inputs])
        self.assertEqual(spec.network, config.network)
        self.assertEqual(spec.limits, SandboxLimits(cpus=3, memory_mib=8192))

    def test_partial_overrides_do_not_leak_between_calls(self):
        config = load_sandbox_config(backend="docker", image="custom:test", limits={"cpus": 4})
        self.assertEqual(config.limits, SandboxLimits(cpus=4, memory_mib=2048, pids_limit=64))
        spec = config.build_spec(workspace_id="replay", primary_workspace=self.workspace)
        self.assertEqual(spec.image, "custom:test")
        self.assertEqual(spec.network.mode, "none")
        self.assertEqual(spec.paths.host_path("/workspace/aggregated.json", write=True),
                         self.workspace / "aggregated.json")
        self.assertEqual(load_sandbox_config(backend="docker").limits.cpus, 1)
        self.assertEqual(load_sandbox_config(backend="docker").image, "evidence:test")
        modified = load_sandbox_config(network={"allow_hosts": []})
        self.assertEqual(modified.network, SandboxNetwork(mode="policy"))
        self.assertEqual(load_sandbox_config(network=SandboxNetwork()).network.mode, "none")

    def test_yaml_cannot_grant_host_paths(self):
        for key in ("mounts", "primary_workspace", "workspace_id", "backend", "env"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                self.source.write_text(f"sbx:\n  image: test\n  {key}: injected\n")
                load_sandbox_config()

    def test_invalid_policies_fail_before_workspace_binding(self):
        for section in (
            "unknown: {image: test}", "sbx: []", "sbx: {}", "sbx: {image: --flag}",
            "sbx: {image: test, guest_workspace: ../outside}",
            "sbx: {image: test, limits: {cpus: true}}",
            "sbx: {image: test, limits: {pids_limit: 123}}",
            "sbx: {image: test, limits: {cpu: 2}}",
            "sbx: {image: test, network: false}",
            "sbx: {image: test, network: {mode: policy, allow_hosts: example.org}}",
            "docker: {image: test, network: {mode: policy}}",
        ):
            backend = "docker" if section.startswith("docker") else "sbx"
            with self.subTest(section=section), self.assertRaisesRegex(ValueError, "sandbox.yaml"):
                self.source.write_text(section)
                load_sandbox_config(backend=backend)

    def test_overrides_cannot_relax_docker_or_mount_checks(self):
        with self.assertRaisesRegex(ValueError, "network.mode"):
            load_sandbox_config(backend="docker", network=SandboxNetwork(mode="policy"))
        with self.assertRaisesRegex(ValueError, "mounts"):
            load_sandbox_config(mounts=[])
        config = load_sandbox_config(backend="docker")
        reference = SandboxMount(host_path=self.inputs, guest_path="/inputs")
        with self.assertRaises(ValueError):
            config.build_spec(workspace_id="replay", primary_workspace=self.workspace,
                              mounts=[reference])
        (self.workspace / "ledger.json").touch()
        with self.assertRaisesRegex(ValueError, "ledger.json"):
            config.build_spec(workspace_id="replay", primary_workspace=self.workspace)

    def test_explicit_file_and_standalone_checkout(self):
        alternate = self.workspace / "alternate.yaml"
        with self.assertRaises(FileNotFoundError):
            load_sandbox_config(alternate)
        alternate.write_text("docker: {image: custom:v2}")
        with patch.object(config_loader, "_PACKAGE_ROOT", self.workspace):
            with self.assertRaisesRegex(ValueError, "explicit"):
                load_sandbox_config()
            with self.assertRaisesRegex(ValueError, "missing sandbox backend"):
                load_sandbox_config(alternate, backend="sbx")
            config = load_sandbox_config(alternate, backend="docker")
            self.assertEqual(config.image, "custom:v2")
            self.assertEqual(config.limits.pids_limit, 256)
