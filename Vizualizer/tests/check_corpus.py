"""Compare live execution and exported paths to the evaluator on all published cases."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from planner import plan_routes
from Benchmakrs.benchmarks_v2.benchmark import evaluate

fields = ('complete', 'unmet_target', 'distance_km', 'makespan_minutes', 'reroute_count')
packets = []
for i, path in enumerate(sorted((ROOT / 'Benchmakrs/benchmarks_v2/cases').glob('*.json')), 1):
    case = json.loads(path.read_text())
    plan = plan_routes(case)
    expected = evaluate(case, plan)
    packets.append({'caseData': case, 'solution': plan, 'expected': {key: expected[key] for key in fields}, 'stock': expected['final_stock']})
    if i % 100 == 0:
        print(f'Prepared {i} cases', flush=True)
script = r'''
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {LiveSimulation} = require('./Vizualizer/live_engine.js');
const packets = JSON.parse(fs.readFileSync(0,'utf8'));
const output = packets.map(({caseData, solution, expected, stock}) => {
  const engine = new LiveSimulation(caseData, solution).advanceTo(caseData.deadline_minutes);
  const actual = engine.metrics();
  for (const [key, value] of Object.entries(expected)) {
    if (typeof value === 'boolean') assert.equal(actual[key], value, caseData.id + ': ' + key);
    else assert.ok(Math.abs(actual[key] - value) < 1e-8, caseData.id + ': ' + key + ' ' + actual[key] + ' != ' + value);
  }
  assert.deepEqual(engine.stock, stock, caseData.id + ': stock');
  return {id:caseData.id, complete:actual.complete, solution: actual.complete ? engine.exportSolution() : null, events:engine.exportCase().events};
});
process.stdout.write(JSON.stringify(output));
'''
result = subprocess.run(['node', '-e', script], cwd=ROOT, input=json.dumps(packets), text=True, capture_output=True)
if result.returncode:
    raise SystemExit(result.stderr)
results = json.loads(result.stdout)
for packet, result in zip(packets, results):
    if result['solution'] is None:
        continue
    actual = evaluate({**packet['caseData'], 'events': result['events']}, result['solution'])
    for key in fields[:-1]:
        expected = packet['expected'][key]
        if abs(actual[key] - expected) > 1e-8:
            raise AssertionError(f"{result['id']}: exported {key}")
summary = {'cases_checked':len(results), 'complete':sum(r['complete'] for r in results),
           'partial':sum(not r['complete'] for r in results), 'mismatches':0}
print(json.dumps(summary), flush=True)
if len(sys.argv)>1:
    Path(sys.argv[1]).write_text(json.dumps(summary,indent=2)+'\n')
