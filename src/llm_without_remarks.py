"""Score every sampled rewrite and keep only the fastest correct source per kernel.

Default/--dry-run previews the experiment. Inference requires --run.
"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import math
import platform
from pathlib import Path
import subprocess
import tempfile
import time

from . import config, llm_local
from . import tsvc_benchmark as benchmark

NO_FEEDBACK = "No compiler feedback is available."


def make_prompt(source, template, feedback=NO_FEEDBACK):
    # Remove TSVC's descriptive optimization hints; keep code/string literals.
    source = benchmark.mask_c(source, comments_only=True)
    return template.format(LOOP_SOURCE=source, FEEDBACK=feedback)


def select_kernels(status_file, *, kernels=None, non_vectorized_only=False, limit=None):
    with status_file.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    names = [row["kernel"] for row in rows]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate kernels in the status CSV")
    if kernels:
        unknown = set(kernels) - set(names)
        if unknown:
            raise ValueError(f"Unknown kernels: {', '.join(sorted(unknown))}")
        if len(kernels) != len(set(kernels)):
            raise ValueError("A kernel was selected more than once")
        selected = list(kernels)
    else:
        selected = [row["kernel"] for row in rows
                    if not non_vectorized_only or row["status"] == "not_vectorized"]
    if limit is not None:
        selected = selected[:limit]
    if not selected:
        raise ValueError("No kernels selected")
    return selected


def compiler_version(compiler):
    try:
        proc = subprocess.run([compiler, "--version"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise benchmark.BenchmarkError(
            f"Cannot run Clang {compiler!r}. Install a Clang toolchain that builds "
            "TSVC (POSIX headers/runtime required) and set CC_BIN or --compiler."
        ) from exc
    if proc.returncode or "clang" not in proc.stdout.lower():
        raise benchmark.BenchmarkError("This experiment requires Clang; compiler --version did not identify Clang")
    return proc.stdout.strip()


def faster_correct(current, candidate):
    """Keep only the lowest measured runtime with passing correctness checks."""
    if candidate.get("status") != "ok" or candidate.get("correct") is not True:
        return current
    seconds = candidate.get("seconds")
    if not isinstance(seconds, (float, int)) or not math.isfinite(seconds) or seconds <= 0:
        return current
    if current is None or seconds < current["seconds"]:
        return candidate
    return current


def write_report(path, settings, kernels, winners, counts):
    """One text file containing settings and only the current winner per kernel."""
    eligible = [row for row in counts.values() if not row["original_vec"]]
    total = sum(row["attempts"] for row in eligible)
    successes = sum(row["successes"] for row in eligible)
    complete = settings["Run status"] == "complete" and len(counts) == len(kernels)
    rates, mean = benchmark.trial_rates(counts, settings["Independent rewrites per kernel"])
    rate = f"{mean:.4%}" if complete and mean is not None else "N/A"
    lines = [f"{settings.get('Arm', 'B0')} trial evaluation", "",
             f"Eligible kernels processed: {len(eligible)}",
             f"Excluded originals: {len(counts) - len(eligible)}",
             f"Eligible trials: {total}",
             f"Correct newly vectorized trials: {successes}",
             f"Per-trial vectorization rate: {rate}"]
    lines.extend(f"{key}: {value}" for key, value in settings.items())
    for kernel in kernels:
        lines.extend(["", "=" * 72, f"Kernel: {kernel}"])
        if kernel in counts:
            row = counts[kernel]
            kernel_rate = f"{rates[kernel]:.4%}" if kernel in rates else "N/A"
            lines.extend([f"Original vectorized: {row['original_vec']}",
                          f"Trials: {row['attempts']}",
                          f"Passed checks: {row['correct']}",
                          f"Correct newly vectorized trials: {row['successes']}",
                          f"Kernel vectorization rate: {kernel_rate}"])
            if row["original_vec"]:
                lines.append("Status: excluded_already_vectorized")
                continue
        winner = winners.get(kernel)
        if winner is None:
            status = "no_correct_rewrite" if counts.get(kernel, {}).get("attempts") else "not_run"
            lines.append(f"Status: {status}")
            continue
        lines.extend([
            "Status: correct",
            f"Winner vectorized: {winner['vectorized']}",
            f"Winner seed: {winner['seed']}",
            f"Time (seconds): {winner['seconds']:.9g}",
            f"Checksum: {winner['checksum']:.17g}",
            "Rewritten code:", winner["code"],
        ])
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(path)


def assess_rewrite(suite, kernel, rewrite, reference_full, reference_check, work, args):
    """Only time candidates passing the standard and randomized small checks."""
    benchmark.validate_rewrite(benchmark.kernel_source(suite, kernel), rewrite, kernel)
    smaller = benchmark.compile_kernel(
        suite, kernel, rewrite, work / "check", compiler=args.compiler,
        workload=benchmark.CHECK_WORKLOAD, cflags=[*config.CFLAGS, *benchmark.BOUNDS_FLAGS],
    )
    match, detail = benchmark.check_small(reference_check, smaller, timeout=args.timeout)
    if not match:
        return {"status": "incorrect", "correct": False, "detail": detail}
    full = benchmark.compile_kernel(suite, kernel, rewrite, work / "full", compiler=args.compiler)
    actual = benchmark.observe(full, timeout=args.timeout)
    match, detail = benchmark.compare_observations(reference_full, actual)
    if not match:
        return {"status": "incorrect", "correct": False, "detail": detail}
    # actual is the full-size observation: checksum and runtime are from the
    # same invocation. No timing repetitions, median, or separate sample files.
    return {"status": "ok", "correct": True, "seconds": actual.seconds,
            "checksum": actual.checksum, "code": rewrite,
            "vectorized": bool(benchmark.vectorized_locations(rewrite, full.diagnostics))}


def run_trial(suite, kernel, trial, prompt, model_info, reference_full, reference_check, work, args):
    """Keep this candidate in memory; all compilation files are temporary."""
    try:
        response = llm_local.call_llm(
            prompt, tag=f"{kernel}_trial{trial}", seed=args.seed + trial - 1,
            save_response=False,
        )
    except (RuntimeError, OSError, ValueError) as exc:
        raise RuntimeError(f"Model request failed for {kernel} trial {trial}: {exc}") from exc
    if response["model_digest"] != model_info["digest"]:
        raise RuntimeError("The installed model changed during the experiment; start a new run")
    if response.get("done_reason") == "length":
        return {"status": "truncated", "correct": False}
    if not response["code"]:
        return {"status": "no_code", "correct": False}
    try:
        return assess_rewrite(
            suite, kernel, response["code"], reference_full, reference_check, work, args,
        )
    except ValueError as exc:
        return {"status": "invalid_rewrite", "correct": False, "detail": str(exc)}
    except benchmark.BenchmarkError as exc:
        return {"status": "evaluation_failed", "correct": False, "detail": str(exc)}


def run_trials(count, workers, task):
    """Bound outstanding work and keep all report updates on the main thread."""
    if workers == 1:
        for trial in range(1, count + 1):
            yield trial, task(trial)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {}
        trials = iter(range(1, count + 1))
        while True:
            while len(pending) < workers:
                trial = next(trials, None)
                if trial is None:
                    break
                pending[pool.submit(task, trial)] = trial
            if not pending:
                return
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                yield pending.pop(future), future.result()


def run_experiment(suite, kernels, template, args, *, arm="b0", feedback=None):
    output = args.output.resolve()
    workers = getattr(args, "workers", 1)
    if output.exists():
        raise FileExistsError(f"Output already exists; choose another --output file: {output}")
    # Fail on missing infrastructure before making any generation request.
    version = compiler_version(args.compiler)
    model_info = llm_local.get_model_info()
    if not model_info.get("digest"):
        raise RuntimeError("Ollama did not provide the model digest")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the destination exclusively. Later updates replace this one file.
    with output.open("x", encoding="utf-8"):
        pass
    settings = {
        "Arm": arm, "Workers": workers,
        "Metric": "Mean across eligible kernels of correct vectorized trials / all attempts per kernel",
        "Vectorization": "Clang positive work-loop remark in target function, excluding nl",
        "Run status": "in_progress", "Started (UTC)": datetime.now(timezone.utc).isoformat(),
        "Kernels": len(kernels), "Independent rewrites per kernel": args.trials,
        "Completed kernels": 0, "Completed rewrites": 0, "Correct rewrites": 0,
        "Current kernel": "", "Current rewrite": "",
        "Model": config.LOCAL_MODEL, "Model digest": model_info["digest"],
        "Quantization": model_info.get("details", {}).get("quantization_level", "unknown"),
        "Temperature": config.TEMPERATURE, "Base seed": args.seed,
        "Max output tokens": config.MAX_TOKENS, "Context tokens": config.LOCAL_CONTEXT_TOKENS,
        "Compiler": version.splitlines()[0], "Compiler flags": " ".join(config.CFLAGS),
        "Platform": platform.platform(),
        "Source SHA256": hashlib.sha256(suite.encode("utf-8")).hexdigest(),
        "Prompt SHA256": hashlib.sha256(template.encode("utf-8")).hexdigest(),
        "Timing": "One full-size kernel call per rewrite; keep the fastest correct rewrite",
        "Full workload": str(benchmark.FULL_WORKLOAD), "Check workload": str(benchmark.CHECK_WORKLOAD),
        "Correctness": "Bounds-checked small inputs, then full-workload checksum and array comparison",
        "Randomized checks": benchmark.RANDOM_CHECKS,
        "Bounds-check flags": " ".join([*config.CFLAGS, *benchmark.BOUNDS_FLAGS]),
        "Float tolerance": f"{benchmark.ABS_TOL} + {benchmark.REL_TOL} * abs(original)",
    }
    if feedback is not None:
        settings["Feedback SHA256"] = hashlib.sha256(
            repr([(k, feedback[k]) for k in kernels]).encode("utf-8")).hexdigest()
        if arm == "b2":
            settings["Feedback source"] = "B2 folder (includes AI-authored references)"
    winners, counts = {}, {}
    write_report(output, settings, kernels, winners, counts)
    start = time.perf_counter()
    try:
        for kernel in kernels:
            source = benchmark.kernel_source(suite, kernel)
            prompt = make_prompt(source, template, feedback[kernel] if feedback is not None else NO_FEEDBACK)
            with tempfile.TemporaryDirectory(prefix=f"{arm}_{kernel}_") as temporary:
                work = Path(temporary)
                reference_full = benchmark.compile_kernel(
                    suite, kernel, source, work / "original_full", compiler=args.compiler)
                counts[kernel] = row = {
                    "original_vec": bool(benchmark.vectorized_locations(source, reference_full.diagnostics)),
                    "attempts": 0, "correct": 0, "successes": 0,
                }
                if row["original_vec"]:
                    settings["Completed kernels"] += 1
                    settings["Current kernel"] = kernel
                    settings["Current rewrite"] = "excluded"
                    write_report(output, settings, kernels, winners, counts)
                    print(f"{kernel} excluded: original already vectorized", flush=True)
                    continue
                check_binary = benchmark.compile_kernel(
                    suite, kernel, source, work / "original_check", compiler=args.compiler,
                    workload=benchmark.CHECK_WORKLOAD, cflags=[*config.CFLAGS, *benchmark.BOUNDS_FLAGS])
                reference_check = benchmark.small_references(check_binary, timeout=args.timeout)
                observed = benchmark.observe(reference_full, timeout=args.timeout)
                valid, detail = benchmark.compare_observations(observed, observed)
                if not valid:
                    raise benchmark.BenchmarkError(f"Invalid reference {kernel}: {detail}")

                def evaluate(trial):
                    # Workers share only immutable observations, never binaries or state paths.
                    with tempfile.TemporaryDirectory(prefix=f"{arm}_rewrite_") as trial_work:
                        return run_trial(suite, kernel, trial, prompt, model_info,
                                         observed, reference_check, Path(trial_work), args)

                for trial, candidate in run_trials(args.trials, workers, evaluate):
                    candidate["seed"] = args.seed + trial - 1
                    correct = candidate.get("correct") is True
                    row["attempts"] += 1
                    row["correct"] += int(correct)
                    if correct and candidate["vectorized"]:
                        row["successes"] += 1
                    winners[kernel] = faster_correct(winners.get(kernel), candidate)
                    settings["Completed rewrites"] += 1
                    settings["Correct rewrites"] += int(correct)
                    settings["Current kernel"] = kernel
                    settings["Current rewrite"] = f"{row['attempts']}/{args.trials}"
                    if row["attempts"] == args.trials:
                        settings["Completed kernels"] += 1
                    write_report(output, settings, kernels, winners, counts)
                    detail = candidate.get("detail", "") if candidate["status"] in ("incorrect", "evaluation_failed") else ""
                    print(f"{kernel} {arm} trial {trial} ({row['attempts']}/{args.trials} done): {candidate['status']} {detail}".rstrip(), flush=True)
                    del candidate
    except BaseException as exc:
        settings["Run status"] = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
        settings["Error"] = str(exc)
        write_report(output, settings, kernels, winners, counts)
        raise
    settings["Run status"] = "complete"
    settings["Finished (UTC)"] = datetime.now(timezone.utc).isoformat()
    elapsed = max(time.perf_counter() - start, time.get_clock_info("perf_counter").resolution)
    throughput = settings["Completed rewrites"] / elapsed
    settings["End-to-end trials per second"] = f"{throughput:.5f}"
    write_report(output, settings, kernels, winners, counts)
    print(f"Throughput: {throughput:.3f} trials/s across {workers} worker(s)")
    return output


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="Actually generate/evaluate rewrites")
    mode.add_argument("--dry-run", action="store_true", help="Preview only (the default)")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--kernels", nargs="+", help="Explicit kernel names, in this order")
    selection.add_argument("--all-kernels", action="store_true", help="All 151 kernels before filtering for available remarks")
    selection.add_argument("--non-vectorized-only", action="store_true", help="Only the 66 previously nonvectorized kernels")
    parser.add_argument("--limit", type=int, help="Use only the first N selected kernels")
    parser.add_argument("--workers", type=int, default=1, help="Concurrent trials. Use 1 for isolated timings.")
    parser.add_argument("--trials", type=int, default=config.TRIALS, help="Independent rewrites per kernel (default: %(default)s)")
    parser.add_argument("--seed", type=int, default=583)
    parser.add_argument("--timeout", type=float, default=120, help="Seconds per executable invocation")
    parser.add_argument("--compiler", default=config.CC)
    parser.add_argument("--output", type=Path, help="New text output file; existing files are never overwritten")
    args = parser.parse_args(argv)
    if args.workers <= 0 or args.trials <= 0 or args.timeout <= 0 or (args.limit is not None and args.limit <= 0):
        parser.error("workers, trials, timeout, and limit must be positive")
    return args


def main(argv=None, *, arm="b0", folder=None):
    args = parse_args(argv)
    if args.output is None:
        args.output = config.ROOT / "results" / f"trials_{arm}_{args.trials}_seed{args.seed}.txt"
    suite = (config.TSVC_SRC / "tsvc.c").read_text(encoding="utf-8")
    template = (config.ROOT / "prompts" / "agent.txt").read_text(encoding="utf-8")
    # Same historical Q4 cohort for every arm. Re-evaluate eligibility on the actual CPU.
    comparison = not (args.kernels or args.all_kernels or args.non_vectorized_only)
    kernels = select_kernels(config.ROOT / "results" / "loop_status.csv",
                             kernels=args.kernels, non_vectorized_only=comparison or args.non_vectorized_only)
    if comparison:
        kernels = [k for k in kernels if k != "s317"]
    feedback = None
    if folder is not None:
        if args.all_kernels or args.non_vectorized_only:
            kernels = [k for k in kernels if (folder / f"{k}.txt").is_file()]
        if not kernels:
            raise ValueError(f"No remarks in {folder}")
    kernels = kernels[:args.limit]
    if folder is not None:
        feedback = {k: (folder / f"{k}.txt").read_text(encoding="utf-8").strip() for k in kernels}
    for kernel in kernels:
        benchmark.kernel_source(suite, kernel)
    if not args.run:
        print(f"PREVIEW ONLY: at most {len(kernels)} kernels x {args.trials} rewrites = {len(kernels) * args.trials} generations")
        print("At run time, skip originals Clang already vectorizes and average eligible kernel rates.")
        print("Kernels:", ", ".join(kernels))
        print(f"Local model: {config.LOCAL_MODEL}; temperature: {config.TEMPERATURE}")
        print("Randomized checks:", benchmark.RANDOM_CHECKS)
        print(f"Output: {args.output} (per-trial rate and fastest correct rewrite per kernel)")
        print(f"Workers: {args.workers}")
        print("No model requests, compilation, benchmark execution, or result files.")
        print(f"\nExample {arm} prompt ({kernels[0]}):\n")
        print(make_prompt(benchmark.kernel_source(suite, kernels[0]), template,
                          feedback[kernels[0]] if feedback is not None else NO_FEEDBACK))
        return 0
    try:
        print("Results:", run_experiment(suite, kernels, template, args, arm=arm, feedback=feedback))
    except (benchmark.BenchmarkError, RuntimeError, OSError, ValueError) as exc:
        print(f"{arm} stopped: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
