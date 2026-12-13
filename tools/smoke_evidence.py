"""Offline orchestrator smoke fixture, explicitly not a scientific run."""
import json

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


def prepare(run):
    (run/'sim').mkdir(exist_ok=True)
    protocol = {'evaluation_points':[{'id':'smoke','parameters':{}}],
                'evaluation_seeds':[101], 'development_seeds':[1],
                'verdict_rules':[{'id':'positive','statistic':'$.smoke_metric','comparison':'>','threshold':0}],
                'combine':'all', 'result_macro_paths':{'SmokeMetric':'$.smoke_metric'}}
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
