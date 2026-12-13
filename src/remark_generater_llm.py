import argparse
import csv
import re
import subprocess
import tempfile
from pathlib import Path

from . import config
from . import llm_local
from .remark_gen import UNKNOWN_BLOCK, _normalize_inst, llvm_tools, parse_ir, tool_version

OUT_DIR = config.ROOT / "remarks" / "llm"
LOG_CSV = config.ROOT / "results" / "llm_remark_log.csv"
KEYS = ["conflict", "kind", "distance", "loop-carried", "suggested fix"]
MAX_ANALYSIS_CHARS = 6000
SEED = 583


def not_vectorized_ranges():
    path = config.ROOT / "results" / "loop_status.csv"
    if not path.exists():
        raise SystemExit(f"{path} not found; run python3 -m src.filter_loops first")
    with path.open(newline="") as handle:
        return {r["kernel"]: (int(r["start_line"]), int(r["end_line"]))
                for r in csv.DictReader(handle) if r["status"] == "not_vectorized"}


def llvm_analysis(clang, opt):
    """{function: Loop Access Analysis text} with !dbg !N replaced by line/col."""
    source = config.TSVC_SRC / "tsvc.c"
    with tempfile.TemporaryDirectory(prefix="remark_llm_") as tmp:
        ll_path = Path(tmp) / "tsvc.ll"
        compiled = subprocess.run(
            [clang, "-g", "-O1", "-fno-vectorize", "-fno-slp-vectorize",
             "-fstrict-aliasing", "-emit-llvm", "-S",
             "-I", str(config.TSVC_SRC), str(source), "-o", str(ll_path)],
            capture_output=True, text=True)
        if compiled.returncode != 0:
            raise SystemExit(compiled.stderr[-2000:])
        analyzed = subprocess.run(
            [opt, "-passes=print<access-info>", "-disable-output", str(ll_path)],
            capture_output=True, text=True)
        if analyzed.returncode != 0:
            raise SystemExit(analyzed.stderr[-2000:])
        ll_text = ll_path.read_text()

    functions = parse_ir(ll_text)   # normalized instruction -> (line, col)
    src_lines = source.read_text().splitlines()

    parts = re.split(r"Printing analysis 'Loop Access Analysis' for function '([^']+)':\n",
                     analyzed.stderr)
    out = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        chunks = [c.strip() for c in re.split(r"(?m)^  :\s*$", body)
                  if ("Report:" in c or "Memory dependences" in c) and "not the innermost" not in c]
        text = annotate("\n\n".join(chunks) or body.strip(), functions.get(name, {}), src_lines)
        if len(text) > MAX_ANALYSIS_CHARS:
            text = text[:MAX_ANALYSIS_CHARS].rsplit("\n", 1)[0] + "\n[truncated]"
        out[name] = text
    return out


def annotate(text, insts, src_lines=()):
    """Drop metadata tags; add the source line/col after each load/store.

    The numbers in '!dbg !N' are renumbered by opt when it prints, so they
    cannot be looked up in the .ll file. Instructions are matched by text.
    """
    out = []
    for line in text.splitlines():
        if re.search(r"\b(load|store) ", line):
            loc = insts.get(_normalize_inst(line))
            arrow = line.rstrip().endswith("->")
            base = re.sub(r",?\s*![A-Za-z0-9.]+\s+!\d+", "", line)
            base = re.sub(r"\s*->\s*$", "", base).rstrip()
            if loc:
                code = src_lines[loc[0] - 1].strip() if 0 < loc[0] <= len(src_lines) else ""
                base += f"   ; source line {loc[0]}, col {loc[1]}: {code}"
            out.append(base + (" ->" if arrow else ""))
        else:
            out.append(line)
    return "\n".join(out)


def numbered_source(lines, lo, hi):
    """The kernel's source with real tsvc.c line numbers; comment-only lines dropped."""
    return "\n".join(f"{n:5d}  {lines[n - 1].rstrip()}" for n in range(lo, hi + 1)
                     if not lines[n - 1].strip().startswith("//"))


def clean(text):
    """Keep only the five-field lines. Returns (text, format_ok)."""
    text = re.sub(r"```[A-Za-z]*", "", text)
    kept = [l.strip() for l in text.splitlines()
            if any(l.strip().lower().startswith(k + ":") for k in KEYS)]
    ok = all(any(l.lower().startswith(k + ":") for l in kept) for k in KEYS)
    return ("\n".join(kept) + "\n") if ok else UNKNOWN_BLOCK, ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="Call the model and write remarks/llm/")
    mode.add_argument("--dry-run", action="store_true", help="Show one prompt only (default)")
    ap.add_argument("--kernels", nargs="+", help="Subset (default: all not-vectorized kernels)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--force", action="store_true", help="Overwrite existing remark files")
    args = ap.parse_args(argv)

    ranges = not_vectorized_ranges()
    names = args.kernels or list(ranges)
    missing = [k for k in names if k not in ranges]
    if missing:
        raise SystemExit(f"Not in the not-vectorized list: {missing}")
    names = names[:args.limit] if args.limit else names

    clang, opt = llvm_tools()
    print("clang:", tool_version(clang))
    print("opt:  ", tool_version(opt))
    source_lines = (config.TSVC_SRC / "tsvc.c").read_text().splitlines()
    analysis = llvm_analysis(clang, opt)
    template = (config.ROOT / "prompts" / "remark_writer.txt").read_text(encoding="utf-8")

    def prompt_for(kernel):
        lo, hi = ranges[kernel]
        info = analysis.get(kernel, "(no Loop Access Analysis output for this function)")
        return template.format(LOOP_SOURCE=numbered_source(source_lines, lo, hi), ACCESS_INFO=info)

    if not args.run:
        print(f"\nPreview only: {len(names)} kernels selected; no model calls, no files written.")
        print(f"\nExample prompt ({names[0]}):\n")
        print(prompt_for(names[0]))
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    new_log = not LOG_CSV.exists()
    with LOG_CSV.open("a", newline="") as log:
        writer = csv.writer(log)
        if new_log:
            writer.writerow(["kernel", "format_ok", "input_tokens", "output_tokens", "model_digest"])
        for kernel in names:
            path = OUT_DIR / f"{kernel}.txt"
            if path.exists() and not args.force:
                print(f"{kernel}: exists, skipped")
                continue
            try:
                result = llm_local.call_llm(prompt_for(kernel), temperature=0.0,
                                            tag=f"{kernel}_remark", seed=SEED)
            except Exception as exc:  # keep going; rerun later resumes
                print(f"{kernel}: model call failed: {exc}")
                continue
            text, ok = clean(result["text"])
            path.write_text(text, encoding="utf-8")
            writer.writerow([kernel, "yes" if ok else "no", result["input_tokens"],
                             result["output_tokens"], result["model_digest"]])
            log.flush()
            print(f"{kernel}: {'ok' if ok else 'bad format -> unknown'}")
    print(f"wrote {OUT_DIR} and {LOG_CSV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())