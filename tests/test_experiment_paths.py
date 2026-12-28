"""Exercise the external workspace and legacy resume paths without using a model."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import wiscientist as controller
from config_loader import config_loader, discovery_root, experiment_root


class ExperimentPathTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wi paths ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / "source"
        self.module = self.project / "modules/wiscientist"
        self.enterContext(patch.object(config_loader, "_PACKAGE_ROOT", self.module))
        self.enterContext(patch.dict(os.environ, AUTO_PAPER2ALE_WORKSPACE=""))

    def test_defaults_and_overrides(self):
        for override, workspace in (
            ("", self.base / "Auto-Paper2ALE-workspaces"),
            ("../another workspace", self.base / "another workspace"),
            (str(self.base / "absolute"), self.base / "absolute"),
        ):
            with self.subTest(override=override):
                os.environ["AUTO_PAPER2ALE_WORKSPACE"] = override
                root = workspace / "experiments/wiscientist"
                self.assertEqual(experiment_root(), root)
                self.assertEqual(discovery_root(), root / "discovery")
                self.assertFalse(root.exists())

    def test_standalone_defaults(self):
        with patch.object(config_loader, "_PACKAGE_ROOT", self.base):
            self.assertIsNone(experiment_root())
            self.assertEqual(discovery_root(), self.base / "discovery")

    def test_resume_by_id_absolute_and_legacy_path(self):
        root = experiment_root()
        self.enterContext(patch.object(controller, "ROOT", self.module))
        self.enterContext(patch.object(controller, "RUNS_DIR", root))
        legacy = self.module / "runs"
        old = legacy / f"paper_test_{controller.date.today().isoformat()}"
        (old / ".git").mkdir(parents=True)
        run = controller.unique_run_dir("paper", "test")
        self.assertEqual(run, root / (old.name + "_2"))
        (run / ".git").mkdir()
        for path in (run, Path(run.name), Path("runs") / run.name):
            self.assertEqual(controller.validate_run_path(path), run)
        for path in (old, Path(old.name), Path("runs") / old.name):
            self.assertEqual(controller.validate_run_path(path), old)
        (legacy / run.name).symlink_to(run, target_is_directory=True)
        self.assertEqual(controller.validate_run_path(legacy / run.name), run)

    def test_reject_paths_outside_run_roots_and_missing_git(self):
        root = experiment_root()
        self.enterContext(patch.object(controller, "ROOT", self.module))
        self.enterContext(patch.object(controller, "RUNS_DIR", root))
        outside = self.base / "unrelated"
        (outside / ".git").mkdir(parents=True)
        (root / "nested/run/.git").mkdir(parents=True)
        (root / "alias").symlink_to(outside, target_is_directory=True)
        for path in (outside, root / "nested/run", Path("nested"), Path("alias"), Path("missing")):
            with self.subTest(path=path), self.assertRaises(controller.WaraError):
                controller.validate_run_path(path)

    def test_discovery_from_another_working_directory(self):
        os.environ["AUTO_PAPER2ALE_WORKSPACE"] = str(self.base / "workspace")
        data = discovery_root()

        def survey(*args):
            subprocess.run([sys.executable, "-B", str(controller.ROOT / "wiscientist.py"), "survey", *args],
                           cwd=self.base, check=True, stdout=subprocess.DEVNULL)

        survey("smoke", "--executor", "stub")
        survey("summary")
        self.assertTrue(list((data / "runs/smoke/receipts").glob("*.receipt.json")))
        self.assertTrue((data / "library_v3/papers.jsonl").is_file())
        survey("smoke", "--executor", "stub", "--runs", str(self.base / "explicit"))
        survey("summary", "--library", str(self.base / "library"))
        self.assertTrue(list((self.base / "explicit/smoke/receipts").glob("*.receipt.json")))
        self.assertTrue((self.base / "library/papers.jsonl").is_file())
