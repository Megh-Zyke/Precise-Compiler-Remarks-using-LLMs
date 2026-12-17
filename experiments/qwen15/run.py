"""Run from the repository root with python3 -m experiments.qwen15.run."""
import argparse, csv, fcntl, json, os, re, subprocess, tempfile, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter as now
from src import config, llm_local as model, tsvc_benchmark as b
from src.llm_without_remarks import make_prompt, NO_FEEDBACK
config.LOCAL_CONTEXT_TOKENS = 8192
cc = config.CC
suite = (config.TSVC_SRC / 'tsvc.c').read_text()
ks = Path(__file__).with_name('kernels.txt').read_text().splitlines()
template = (config.ROOT / 'prompts/agent.txt').read_text()
folders = {'b1': 'clang', 'v1': 'llm_v1', 'v2': 'llm'}

def prompt_for(k, a):
    feedback = (config.ROOT / 'remarks' / folders[a] / (k + '.txt')).read_text().strip() if a in folders else NO_FEEDBACK
    return make_prompt(b.kernel_source(suite, k), template, feedback)

def compile_one(*args, **kwargs):
    return b.compile_kernel(*args, **kwargs, legacy_qwen15=True)

def save(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.partial')
    tmp.write_text(json.dumps(row, indent=2) + '\n')
    tmp.replace(path)

def locations(code, binary):
    text = binary.diagnostics.replace(str(binary.path.parent / 'b0_candidate.c') + ':', 'b0_candidate.c:')
    return b.vectorized_locations(code, text)

def reference(k):
    orig = b.kernel_source(suite, k)
    observations = {}
    with tempfile.TemporaryDirectory() as tmp:
        for mode in ('full', 'small', 'bounds'):
            binary = compile_one(suite, k, orig, Path(tmp) / mode, compiler=cc, workload=b.FULL_WORKLOAD if mode == 'full' else b.CHECK_WORKLOAD, cflags=config.CFLAGS + b.BOUNDS_FLAGS if mode == 'bounds' else None)
            if mode == 'full':
                loc = locations(orig, binary)
                print(k, 'original', loc, flush=True)
                original_locs = loc
            obs = b.observe(binary)
            assert b.compare_observations(obs, obs)[0]
            observations[mode] = obs
    save(root / 'refs' / k / 'original.json', dict(eligible=not original_locs, vectorized=bool(original_locs), locations=original_locs, node=os.uname().nodename))
    return observations

def evaluate(k, code, ref):
    refs = {k: ref}
    t = now()
    row = dict(compile_s=0, compare_s=0, vectorized=None, compiled=None, passed=False, seconds=None, checksum=None, checks=False, error='')
    try:
        if not code:
            raise ValueError('no code')
        orig = b.kernel_source(suite, k)
        b.validate_rewrite(orig, code, k)
        import re

        def calls(src):
            return set(re.findall('\\b(\\w+)\\s*\\(', b.mask_c(src)))
        extra = calls(code) - calls(orig) - {'if', 'while', 'sizeof', 'switch', 'real_t', 'int', 'float', 'double', 'for', 'return'}
        if extra:
            raise ValueError(str(extra))
        with tempfile.TemporaryDirectory() as tmp:
            for mode in ('small', 'full', 'bounds'):
                a = now()
                try:
                    binary = compile_one(suite, k, code, Path(tmp) / mode, compiler=cc, workload=b.FULL_WORKLOAD if mode == 'full' else b.CHECK_WORKLOAD, cflags=config.CFLAGS + b.BOUNDS_FLAGS if mode == 'bounds' else None)
                finally:
                    row['compile_s'] += now() - a
                row['compiled'] = True
                if mode == 'full':
                    row['locations'] = locations(code, binary)
                    row['vectorized'] = bool(row['locations'])
                a = now()
                try:
                    obs = b.observe(binary)
                    if mode == 'full':
                        row.update(seconds=obs.seconds, checksum=obs.checksum)
                    match, detail = b.compare_observations(refs[k][mode], obs)
                    if not match:
                        raise ValueError(mode + ' ' + detail)
                    if mode == 'full':
                        row['passed'] = True
                finally:
                    row['compare_s'] += now() - a
        row['checks'] = True
    except (ValueError, b.BenchmarkError) as e:
        row['error'] = str(e)[:400]
    row['eval_s'] = now() - t
    return row
arms = ['b0', 'b1', 'v1', 'v2']
digest = 'dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364'

def csvfile(name, rows):
    path = root / name
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys((key for r in rows for key in r))))
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)

def report(rows):
    """Select the fastest small/full pass before checking bounds and vectorization."""
    if not rows:
        return
    csvfile('trials.csv', list(rows.values()))
    groups = []
    for k in ks:
        for a in arms:
            trials = [rows[k, a, i] for i in range(1, 16) if (k, a, i) in rows]
            if not trials:
                continue
            eligible = trials[0]['eligible']
            if any((t['eligible'] != eligible for t in trials)):
                raise RuntimeError('Eligibility changed during resume')
            g = dict(kernel=k, arm=a, eligible=eligible, scored=len(trials))
            for n in [5, 15]:
                if all(((k, a, i) in rows for i in range(1, n + 1))):
                    win = min((rows[k, a, i] for i in range(1, n + 1) if rows[k, a, i]['passed']), key=lambda t: t['seconds'], default=None)
                    g[f'winner_{n}'] = win['trial'] if win else None
                    g[f'success_{n}'] = bool(win and win['success']) if eligible else None
            groups.append(g)
    csvfile('summary.csv', groups)
    totals = []
    for a in arms:
        trials = [r for r in rows.values() if r['arm'] == a]
        eligible = [r for r in trials if r['eligible']]
        r = dict(arm=a, scored=len(trials), remaining=975 - len(trials), eligible_trials=len(eligible), trial_wins=sum((t['success'] for t in eligible)))
        r['trial_rate'] = r['trial_wins'] / len(eligible) if eligible else None
        for n in [5, 15]:
            vals = [g[f'success_{n}'] for g in groups if g['arm'] == a and g.get(f'success_{n}') is not None]
            r[f'eligible_kernels_{n}'] = len(vals)
            r[f'kernel_wins_{n}'] = sum(vals)
            r[f'kernel_rate_{n}'] = sum(vals) / len(vals) if vals else None
        totals.append(r)
    csvfile('rates.csv', totals)

def generate(k, a, i, folder):
    prompt = prompt_for(k, a)
    request = prompt
    seed = 582 + i
    row = dict(kernel=k, arm=a, trial=i, seed=seed, inference_s=0, repair_s=0, syntax_s=0, repairs=0, tokens=0, syntax_ok=None, raw=[])
    for attempt in range(4):
        cache = folder / f'call{attempt}.json'
        if not cache.exists():
            for retry in range(3):
                try:
                    t = now()
                    res = model.call_llm(request, seed=seed + 100 * attempt, tag=f'{k}_{a}_{i}_{attempt}', save_response=True, raw_dir=folder)
                    if res['model_digest'] != digest:
                        raise RuntimeError('Unexpected Qwen digest')
                    save(cache, dict(path=Path(res['raw_path']).name, elapsed=now() - t))
                    break
                except (RuntimeError, OSError):
                    if retry == 2:
                        raise
                    time.sleep(5)
        saved = json.loads(cache.read_text())
        raw = folder / saved['path']
        record = json.loads(raw.read_text())
        if record['model_digest'] != digest or record['options']['seed'] != seed + 100 * attempt or record['prompt'] != request:
            raise RuntimeError('Incompatible cached response')
        row['raw'].append(str(raw.relative_to(root)))
        row['repair_s' if attempt else 'inference_s'] += saved['elapsed']
        row['tokens'] += record['output_tokens']
        row['repairs'] = attempt
        code = model.extract_code(record['response'])
        row['truncated'] = record['done_reason'] == 'length'
        if not code or row['truncated']:
            break
        t = now()
        check = subprocess.run([cc, '-fsyntax-only', '-x', 'c', '-I', str(config.TSVC_SRC), '-'], input=b.build_source(suite, k, code), text=True, capture_output=True, timeout=60)
        row['syntax_s'] += now() - t
        row['syntax_ok'] = check.returncode == 0
        if row['syntax_ok']:
            break
        (folder / f'errors{attempt}.txt').write_text(check.stderr)
        request = prompt + '\nRepair only compilation errors in your previous answer:\n' + code + '\n' + check.stderr[-1800:]
    return (row, None if row['truncated'] else code)

def main():
    global root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=config.ROOT / 'results/raw/qwen15')
    parser.add_argument('--limit', type=int, help='Maximum new trials this invocation')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--run', action='store_true', help='Generate and evaluate pending trials')
    mode.add_argument('--status', action='store_true', help='Show progress without calling Ollama')
    args = parser.parse_args()
    root = args.output
    if not args.run:
        done = sum(1 for _ in (root / 'data').glob('*/*/*/result.json'))
        print(f'{done}/3900 trials saved in {root}')
        if (root / 'rates.csv').exists():
            print((root / 'rates.csv').read_text())
        return
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive')
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.limit)

def run(limit):
    rows = {}
    for path in (root / 'data').glob('*/*/*/result.json'):
        row = json.loads(path.read_text())
        rows[row['kernel'], row['arm'], row['trial']] = row
    report(rows)
    if len(rows) == 3900:
        print('All trials complete')
        return
    if model.get_model_info()['digest'] != digest:
        raise RuntimeError(f'Expected Qwen digest {digest}')
    pending = []

    def collect(wait=False):
        for future, row, folder in pending[:]:
            if not wait and not future.done():
                continue
            row.update(future.result())
            if row['syntax_ok'] is False:
                row['compiled'] = False
            row['success'] = bool(row['checks'] and row['vectorized']) if row['eligible'] else None
            save(folder / 'result.json', row)
            rows[row['kernel'], row['arm'], row['trial']] = row
            pending.remove((future, row, folder))
            print(len(rows), row['kernel'], row['arm'], row['trial'], row['success'], flush=True)
        report(rows)

    with ProcessPoolExecutor(4) as pool:
        for k in ks:
            todo = [(a, i) for i in range(1, 16) for a in arms if (k, a, i) not in rows]
            if not todo:
                continue
            ref = reference(k)
            eligible = json.loads((root / 'refs' / k / 'original.json').read_text())['eligible']
            if any(r['eligible'] != eligible for r in rows.values() if r['kernel'] == k):
                raise RuntimeError('Original eligibility changed. Use a fresh output directory.')
            for a, i in todo[:limit]:
                folder = root / 'data' / k / a / str(i)
                folder.mkdir(parents=True, exist_ok=True)
                row, code = generate(k, a, i, folder)
                row['eligible'] = eligible
                pending.append((pool.submit(evaluate, k, code, ref), row, folder))
                collect(len(pending) >= 10)
            collect(True)
            if limit is not None:
                limit -= len(todo[:limit])
                if not limit:
                    return

if __name__ == '__main__':
    main()
