"""Offline resource policy tests. No sandbox daemon, model or network needed."""
from __future__ import annotations

import json
import os
from dataclasses import FrozenInstanceError, replace
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import unittest

from sandbox import SandboxLimits, SandboxMount, SandboxNetwork, SandboxPathMapping, SandboxSpec


class SandboxResourceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="resource test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.work = self.root / "task"
        self.inputs = self.root / "inputs"
        self.state = self.root / "controller"
        for directory in (self.work, self.inputs, self.state):
            directory.mkdir()
        self.reference = SandboxMount(host_path=self.inputs, guest_path="/inputs")

    def spec(self, backend="sbx", **kwargs):
        return SandboxSpec(backend=backend, workspace_id="run-01", image="test:v1",
                           primary_workspace=self.work, **kwargs)

    def test_codex_exchange_and_read_only_references(self):
        spec = self.spec(mounts=[self.reference],
                         network=SandboxNetwork(mode="policy", allow_hosts=["model.example.org"]))
        self.assertEqual([m.mode for m in spec.all_mounts], ["rw", "ro"])
        for name in ("sim/protocol.json", "scratch/registration_request.json",
                     "scratch/registration_receipt.json"):
            host = self.work / name
            guest = PurePosixPath("/workspace") / name
            self.assertEqual(spec.paths.guest_path(host, write=True), guest)
            self.assertEqual(spec.paths.host_path(guest, write=True), host)
        source = self.inputs / "skeleton.pdf"
        source.write_bytes(b"fixture")
        spec.paths.require_read_only([source])
        self.assertEqual(spec.paths.host_path("/inputs/skeleton.pdf"), source)
        with self.assertRaises(PermissionError):
            spec.paths.host_path("/inputs/new", write=True)
        with self.assertRaises(PermissionError):
            spec.paths.guest_path(source, write=True)
        with self.assertRaises(PermissionError):
            spec.paths.require_read_only([self.work])

    def test_docker_is_offline_with_one_computation_copy(self):
        spec = self.spec("docker", guest_workspace="/computation")
        self.assertEqual(spec.network.mode, "none")
        self.assertEqual(spec.limits.pids_limit, 256)
        self.assertEqual(spec.paths.host_path("/computation/aggregated.json", write=True),
                         self.work / "aggregated.json")
        with self.assertRaises(ValueError):
            self.spec("docker", network=SandboxNetwork(mode="policy"))
        with self.assertRaises(ValueError):
            self.spec("docker", mounts=[self.reference])
        limits = SandboxLimits(cpus=1, memory_mib=1024, pids_limit=64)
        self.assertEqual(self.spec("docker", limits=limits).limits, limits)
        with self.assertRaisesRegex(ValueError, "pids_limit"):
            self.spec("sbx", limits=limits)
        with self.assertRaisesRegex(ValueError, "512"):
            self.spec("sbx", limits=SandboxLimits(memory_mib=511))

    def test_mount_validation(self):
        file = self.root / "regular"
        file.touch()
        link = self.root / "link"
        link.symlink_to(self.work, target_is_directory=True)
        for host in ("/", "relative", self.root / ".." / self.root.name, link, file, Path.home(),
                     Path(__file__).resolve().parents[1]):
            with self.subTest(host=host), self.assertRaises(ValueError):
                SandboxMount(host_path=host, guest_path="/test")
        for guest in ("/", "//root", "relative", "/foo/../bar", "/a:ro", "/a,b", "/a\n", "/a\\b"):
            with self.subTest(guest=guest), self.assertRaises(ValueError):
                SandboxMount(host_path=self.inputs, guest_path=guest)
        with self.assertRaises(FileNotFoundError):
            SandboxMount(host_path=self.root / "missing", guest_path="/data")
        with self.assertRaises(ValueError):
            replace(self.reference, mode="write")

    def test_disjoint_grants_in_both_namespaces(self):
        nested = self.work / "private"
        nested.mkdir()
        for host in (self.work, nested, self.root):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, "Host mounts"):
                self.spec(mounts=[SandboxMount(host_path=host, guest_path="/other")])
        for guest in ("/work", "/work/root", "/work/root/docs"):
            with self.subTest(guest=guest), self.assertRaisesRegex(ValueError, "Guest mounts"):
                self.spec(guest_workspace="/work/root", mounts=[replace(self.reference, guest_path=guest)])
        with self.assertRaises(ValueError):
            SandboxPathMapping(mounts=())

    def test_mapping_denies_traversal_siblings_and_missing_private_outputs(self):
        mapping = self.spec().paths
        for host in (self.work / ".." / "task", self.root / "task2", self.inputs, "relative",
                     self.work / ".git" / "objects", self.work / "ledger.json"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                mapping.guest_path(host)
        for guest in ("/workspace/../workspace/file", "file", "/workspace2", "/workspace/.ledger.json.tmp",
                      "/workspace/evaluation/data.json", "/workspace/.executor/session"):
            with self.subTest(guest=guest), self.assertRaises(ValueError):
                mapping.host_path(guest, write=True)

    def test_revalidate_after_directory_or_file_replacement(self):
        spec = self.spec(mounts=[self.reference])
        spec.validate_paths(private_directory=self.state)
        for private in (self.work, self.inputs, self.root):
            with self.subTest(private=private), self.assertRaises(ValueError):
                spec.validate_paths(private_directory=private)
        original = self.state / "record"
        original.write_text("private")
        alias = self.work / "result"
        alias.hardlink_to(original)
        with self.assertRaisesRegex(ValueError, "Links"):
            spec.validate_paths()
        with self.assertRaises(ValueError):
            spec.paths.host_path("/workspace/result")
        alias.unlink()
        alias.symlink_to(self.state, target_is_directory=True)
        with self.assertRaises(ValueError):
            spec.paths.guest_path(alias / "record")
        with self.assertRaises(ValueError):
            spec.paths.host_path("/workspace/result/record")
        with self.assertRaises(ValueError):
            spec.validate_paths()
        alias.unlink()
        self.inputs.rename(self.root / "old-inputs")
        self.inputs.symlink_to(self.state, target_is_directory=True)
        with self.assertRaises(ValueError):
            spec.validate_paths()
        with self.assertRaises(ValueError):
            spec.paths.host_path("/inputs/record")

    def test_private_records_rejected_even_on_read_only_mounts(self):
        nested = self.inputs / "copy"
        nested.mkdir()
        for name in (".git", ".env", ".executor", ".codex", "ledger.json", ".ledger.json.tmp",
                     "ledger.json.bak", "auth.json", "evaluation", "review", "docker.sock"):
            entry = nested / name
            entry.touch()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Private entry"):
                self.spec(mounts=(self.reference,))
            entry.unlink()
        (self.work / "ledger.json").touch()
        with self.assertRaises(ValueError):
            self.spec("docker")

    def test_special_files_rejected_without_opening_them(self):
        os.mkfifo(self.work / "pipe")
        with self.assertRaisesRegex(ValueError, "special files"):
            self.spec()

    def test_manifest_and_fingerprint_bind_the_entire_grant(self):
        grants = [self.reference]
        hosts = ["Model.Example.org"]
        spec = self.spec(mounts=grants, network=SandboxNetwork(mode="policy", allow_hosts=hosts))
        grants.clear()
        hosts.clear()
        self.assertEqual(spec.mounts, (self.reference,))
        self.assertEqual(spec.network.allow_hosts, ("model.example.org",))
        with self.assertRaises(FrozenInstanceError):
            spec.image = "other"
        self.assertEqual(json.loads(json.dumps(spec.manifest())), spec.manifest())
        self.assertEqual(replace(spec).fingerprint(), spec.fingerprint())
        for change in ({"workspace_id": "run-02"}, {"image": "test:v2"}, {"network": SandboxNetwork()},
                       {"limits": SandboxLimits(cpus=3)}, {"guest_workspace": "/other"},
                       {"mounts": [replace(self.reference, mode="rw")]}):
            with self.subTest(change=change):
                self.assertNotEqual(replace(spec, **change).fingerprint(), spec.fingerprint())

    def test_invalid_settings(self):
        for key in ("cpus", "memory_mib", "pids_limit"):
            for value in (True, 0, -1, 1.5):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    SandboxLimits(**{key: value})
        for change in ({"backend": "host"}, {"image": "--flag"}, {"image": "bad tag"},
                       {"workspace_id": " "}, {"limits": {}}, {"mounts": "bad"}, {"network": False}):
            with self.subTest(change=change), self.assertRaises((TypeError, ValueError)):
                replace(self.spec(), **change)

    def test_network_rules_are_explicit_and_unambiguous(self):
        self.assertEqual(self.spec().network.mode, "none")
        with self.assertRaises(ValueError):
            SandboxNetwork(allow_hosts=["model.example"])
        for rules in ("abc", ["*"], ["--other"], ["a,b"], [" "], ["foo", "FOO"]):
            with self.subTest(rules=rules), self.assertRaises((TypeError, ValueError)):
                SandboxNetwork(mode="policy", allow_hosts=rules)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            SandboxNetwork(mode="policy", allow_hosts=["host"], deny_hosts=["Host"])
