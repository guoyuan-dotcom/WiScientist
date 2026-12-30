"""Opt-in Linux integration test with a local JSONL peer and no model traffic."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import wiscientist as controller
from config_loader import load_codex_config, load_sandbox_config
from runtime.linux import PYTHON, paper_preflight
from sandbox import SandboxNetwork
from tools import smoke_evidence


_AGENT = r'''
import hashlib, json, subprocess, sys, time
from pathlib import Path

assert str(Path.cwd()) == sys.argv[sys.argv.index('-C') + 1] == '/workspace'
assert '--json' in sys.argv and '--search' not in sys.argv and sys.argv[-1] == '-'
prompt = sys.stdin.read()
assert not any(Path(p).exists() for p in ('.git', 'ledger.json', 'launch.log', 'review',
                                          'evaluation', '.executor', '.env'))
print(json.dumps({'type':'thread.started', 'thread_id':'smoke'}), flush=True)
if 'Phase A is complete.' in prompt:
    assert Path('COLLEAGUE.md').is_file()
    assert Path('evidence_report.md').read_text().splitlines()[2] == 'PASS'
    assert json.loads(Path('results.json').read_text())['smoke_metric'] == 0.875
    with Path('STATUS.md').open('a') as status:
        status.write('\n\n## Colleague response\n')
        for i in range(1, 4):
            status.write(f'### Question {i}\nOffline fixture response.\n')
    Path('main.tex').write_text(Path('scratch/fixture.tex').read_text())
    print(json.dumps({'type':'turn.completed', 'usage':{'input_tokens':5, 'output_tokens':2}}))
    sys.exit(0)
assert 'Execute Phase A' in prompt
Path('scratch/sim').rename('sim')
digest = hashlib.sha256(Path('sim/protocol.json').read_bytes()).hexdigest()
tmp = Path('scratch/request.tmp')
tmp.write_text(json.dumps({'sha256':digest}))
tmp.replace('scratch/registration_request.json')
receipt = Path('scratch/registration_receipt.json')
deadline = time.monotonic() + 40
while not receipt.exists():
    assert time.monotonic() < deadline, "registration timed out"
    time.sleep(0.1)
record = json.loads(receipt.read_text())
assert record['status'] == 'registered' and record['protocol_sha256'] == digest, record
results = json.loads(Path('scratch/expected.json').read_text())
results['registration_commit'] = record['commit_hash']
Path('results.json').write_text(json.dumps(results))
Path('figures').mkdir()
for name in ('sim/generate.py', 'sim/plot.py'):
    subprocess.run([sys.executable, '-B', name], check=True)
Path('STATUS.md').write_text('## Falsification protocol\n' + record['commit_hash'])
Path('ANALYSIS.md').write_text('Offline sandbox integration test.')
Path('phase_a_figures.json').write_text('["figures/stub.pdf"]')
Path('PHASE_A_DONE').write_text('PHASE_A_DONE\n')
print(json.dumps({'type':'turn.completed', 'usage':{'input_tokens':13, 'output_tokens':7}}))
'''


class PaperSandboxSmoke(unittest.TestCase):
    def test_paper_phases(self):
        config = load_codex_config()
        peer = replace(config, command=[PYTHON, 'scratch/agent.py', *config.command[1:]],
                       timeout_seconds=70)
        offline = load_sandbox_config(network=SandboxNetwork())
        with (tempfile.TemporaryDirectory(prefix="wi-run-") as td,
              patch.object(controller, "RUNS_DIR", Path(td).resolve()),
              patch("config_loader.load_sandbox_config", return_value=offline),
              patch("config_loader.load_codex_config", return_value=peer)):
            run, _ = controller.provision_paper(
                next((controller.ROOT / "discovery/exemplar").glob("*.pdf")),
                sionna_mode="off", executor="codex", max_rounds=1, smoke=True,
                runtime_settings=controller.resolved_runtime_settings(controller.load_config()),
                startup_preflight=None, executor_runtime=paper_preflight())
            scratch = run / "scratch"
            smoke_evidence.prepare(scratch)
            (scratch / "expected.json").write_text(json.dumps(smoke_evidence.results(scratch, "")))
            (scratch / "agent.py").write_text(_AGENT)
            (scratch / "fixture.tex").write_text(controller._stub_paper_source())
            controller.run_initial_phases(run)
            ledger = controller.load_ledger(run)
            result = ledger["initial_phases"]["phase_a"]
            self.assertEqual(result["usage"]["input_tokens"], 13)
            self.assertEqual(result["registration"]["status"], "registered")
            self.assertTrue(ledger["evidence_verification"]["passed"])
            self.assertEqual(ledger["initial_stage"], "complete")
            self.assertEqual(ledger["state"], "gates_pending")
            self.assertEqual(ledger["initial_execution"]["usage"]["input_tokens"], 18)
            self.assertEqual(ledger["initial_execution"]["usage"]["output_tokens"], 9)
            self.assertEqual((run / "main.tex").read_text(), controller._stub_paper_source())
