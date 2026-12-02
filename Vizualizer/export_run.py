"""Validate the downloaded live bundle, then split it for the common evaluator.

From the repository root:
python3 Vizualizer/export_run.py ~/Downloads/role4-run.json --output work/demo-run
"""
import argparse
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Benchmakrs.benchmarks_v2.benchmark import evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        bundle = json.loads(args.bundle.read_text(encoding='utf-8'))
        metrics = evaluate(bundle['caseData'], bundle['solution'])
        for field in ('complete', 'unmet_target', 'distance_km', 'makespan_minutes'):
            claimed = bundle['metrics'][field]
            if type(claimed) is not type(metrics[field]) and not (type(claimed) in (int, float) and type(metrics[field]) in (int, float)):
                raise ValueError(f'Invalid exported metric type: {field}')
            if not math.isfinite(claimed) or abs(metrics[field] - claimed) > 1e-8:
                raise ValueError(f'Exported metric differs from the evaluator: {field}')
        args.output.mkdir(parents=True, exist_ok=True)
        for name, value in [('case', bundle['caseData']), ('solution', bundle['solution']), ('metrics', metrics)]:
            (args.output / f'{name}.json').write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps({key: metrics[key] for key in ('complete','unmet_target','distance_km','makespan_minutes')}, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
