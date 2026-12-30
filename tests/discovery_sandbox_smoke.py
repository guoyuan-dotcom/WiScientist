"""Opt-in offline Discovery handoff with real sbx and a scripted JSONL peer."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from config_loader import load_codex_config, load_sandbox_config
from discovery.discovery import executors, latex, report
from discovery.discovery.library import Library
from runtime.linux import PYTHON
from sandbox import SandboxNetwork


_AGENT = r'''
import json, sys
from pathlib import Path

assert sys.stdin.read() == 'Work in /workspace'
assert str(Path.cwd()) == sys.argv[sys.argv.index('-C') + 1] == '/workspace'
assert '--search' not in sys.argv
assert not Path('receipts').exists() and not Path('.env').exists()
mode = sys.argv[sys.argv.index('-s') + 1]
Path('output.txt').write_text(mode)
print(json.dumps({'type':'thread.started', 'thread_id':'discovery'}))
print(json.dumps({'type':'item.completed', 'item':{'type':'agent_message', 'text':mode}}))
print(json.dumps({'type':'turn.completed', 'usage':{'input_tokens':3, 'output_tokens':2}}))
'''


class DiscoverySandboxSmoke(unittest.TestCase):
    def test_skeleton_and_cover(self):
        with tempfile.TemporaryDirectory(prefix="wi-portfolio-") as td:
            lib = Library(Path(td) / "library")
            lib.append("skeletons", {"id": "sk:T1-01", "topic": "T1", "ok": True, "title": "Fixture"})
            work = lib.skeleton_dir("sk_T1-01")
            source = work / "skeleton.md"
            source.write_text("# Fixture\n\n## Abstract\n\nOffline.\n\n## Introduction\n\nHello.\n")
            self.assertEqual(latex.build_pdf(source, library_root=lib.root), work / "skeleton.pdf")
            bundle = report.bundle(lib, "T1", "Smoke", Path(td) / "report")
            self.assertIsNotNone(bundle)
            from pypdf import PdfReader
            self.assertEqual(len(PdfReader(bundle).pages), 2)

    def test_write_and_score(self):
        config = load_codex_config()
        peer = replace(config, command=[PYTHON, 'agent.py', *config.command[1:]])
        offline = load_sandbox_config(network=SandboxNetwork())
        with (tempfile.TemporaryDirectory(prefix="wi-survey-") as td,
              patch("config_loader.load_sandbox_config", return_value=offline),
              patch("config_loader.load_codex_config", return_value=peer)):
            work = Path(td)
            (work / "agent.py").write_text(_AGENT)
            (work / ".env").write_text("private")
            for phase, mode in (("skeleton_write", "workspace-write"), ("score", "read-only")):
                spec = executors.ExecutorSpec(network=False, search=False, sandbox=mode, timeout_s=30)
                prompt = "Work in " + executors.prompt_workdir(spec, work)
                receipt = executors.run(prompt, work, spec, phase)
                self.assertEqual(receipt.returncode, 0, Path(receipt.stderr_path).read_text())
                self.assertEqual(receipt.result_text, mode)
                self.assertEqual(receipt.session_id, "discovery")
                self.assertEqual(receipt.usage["input_tokens"], 3)
                self.assertEqual((work / "output.txt").read_text(), "workspace-write")
