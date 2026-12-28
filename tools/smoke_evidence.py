"""Offline orchestrator smoke fixture, explicitly not a scientific run."""
import json
import sys

EVALUATOR = '''import argparse, json
p=argparse.ArgumentParser()
p.add_argument('--point'); p.add_argument('--seed', type=int)
a=p.parse_args()
print(json.dumps(dict(point=a.point, seed=a.seed, status='ok', values={'smoke_metric':0.875})))
'''
AGGREGATOR = '''import argparse, json
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--units'); p.add_argument('--output')
a=p.parse_args()
units=json.loads(Path(a.units).read_text())
Path(a.output).write_text(json.dumps({'smoke_metric':sum(u['values']['smoke_metric'] for u in units)/len(units)}))
'''
GENERATOR = '''import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
value=json.loads((root/'results.json').read_text())['smoke_metric']
(root/'results.tex').write_text('\\\\newcommand{\\\\SmokeMetric}{'+format(value,'.3f')+'}\\n')
'''

PLOT = '''import json
from pathlib import Path
from matplotlib import pyplot as plt

metric = json.loads(Path('results.json').read_text())['smoke_metric']
fig, ax = plt.subplots(figsize=(3.45, 2.25))
ax.bar(['Smoke'], [metric])
ax.set_ylim(0, 1)
for label in ax.get_xticklabels() + ax.get_yticklabels():
    label.set_fontfamily('cmr10')
fig.savefig('figures/stub.pdf')
'''


def render_linux(run, *, plot):
    """Build the smoke macros and optional plot from isolated copies of registered inputs."""
    import tempfile
    from pathlib import Path
    from tools.evidence import isolated_run, safe_file
    from runtime.linux import PYTHON

    with tempfile.TemporaryDirectory(prefix="wi-figure-") as tmp:
        tree = Path(tmp).resolve()
        (tree / "figures").mkdir()
        (tree / "sim").mkdir()
        for name in ("sim/generate.py", "sim/plot.py", "results.json"):
            (tree / name).write_bytes(safe_file(run, name).read_bytes())
        isolated_run(tree, PYTHON, ["sim/generate.py"], 60)
        (run / "results.tex").write_bytes(safe_file(tree, "results.tex").read_bytes())
        if plot:
            isolated_run(tree, PYTHON, ["sim/plot.py"], 60)
            (run / "figures").mkdir(exist_ok=True)
            (run / "figures/stub.pdf").write_bytes(safe_file(tree, "figures/stub.pdf").read_bytes())


def prepare(run):
    (run/'sim').mkdir(exist_ok=True)
    protocol = {'evaluation_points':[{'id':'smoke','parameters':{}}],
                'evaluation_seeds':[101], 'development_seeds':[1],
                'verdict_rules':[{'id':'positive','statistic':'$.smoke_metric','comparison':'>','threshold':0}],
                'combine':'all', 'result_macro_paths':{'SmokeMetric':'$.smoke_metric'}}
    if sys.platform == "linux":
        (run / "sim/plot.py").write_text(PLOT)
    for name, text in {'evaluate_point.py':EVALUATOR, 'aggregate.py':AGGREGATOR,
                       'generate.py':GENERATOR, 'protocol.json':json.dumps(protocol)}.items():
        (run/'sim'/name).write_text(text)


def results(run, commit):
    from tools.evidence import verdict, paper_type_from_run
    protocol=json.loads((run/'sim/protocol.json').read_text())
    result={'smoke_metric':0.875, 'evaluation_units':[{'point':'smoke', 'seed':101,
            'status':'ok','values':{'smoke_metric':0.875}}], 'registration_commit':commit,
            'previous_evaluation':[]}
    result['falsification_outcome']=verdict(protocol,result, paper_type=paper_type_from_run(run, protocol))
    return result
