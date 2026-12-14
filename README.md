# Precise compiler remarks for LLM optimization agents (EECS 583)

Question: how much of the gain from hand-written precise compiler remarks does an
LLM-generated remark recover, when an LLM agent rewrites loops so Clang vectorizes them?

## Arms (same agent, prompt, model, temperature, loops in every arm)
- B0: no remarks
- B1: Clang's standard remarks
- B2: hand-written precise remarks (style of arXiv 2604.13927). A reviewed subset is in remarks/handwritten/; the rest of the kernels are still open.
- Ours: remarks/generated/, filled by src/remark_gen.py from LLVM LoopAccess. prompts/remark_writer.txt is the LLM version of that format and has not been run.

## Pinned settings (see src/config.py; changing them invalidates earlier runs)
- Compiler: clang (record `clang --version` below), flags `-O3 -fstrict-aliasing -march=native`
- Model / temperature / trials: set in src/config.py
- Benchmark: third_party/TSVC_2 (UoB-HPC/TSVC_2)

Recorded versions:
- clang: (fill in)
- opt:   (fill in)

## Quick start
    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env        # then add your API key
    git submodule update --init  # if third_party/TSVC_2 is empty
    python3 src/filter_loops.py   # which TSVC kernels does Clang fail to vectorize?
    python3 -m src.remark_gen     # LLVM LoopAccess -> remarks/generated/
    python3 -m src.correctness    # self-test the checksum checker

## Local LLM alternative (no Anthropic access needed)

Use `src.llm_local` for Qwen2.5-Coder 7B through local Ollama, with the same
prompt templates and response interface as `src.llm`. See
[local setup and usage](docs/local_llm.md). On this Windows workspace:

    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_local_llm.ps1
    python -m src.llm_without_remarks --dry-run --kernels s212 --trials 1

## Correctness checks across all arms

B0, B1, B2 and both generated-remark modes now require each rewrite to pass
the standard small input, **five reproducible randomized inputs**, and the
full TSVC workload. The [saved-winner evaluator](src/vectorization_rate.py)
uses the same checks. Only the full workload contributes to the reported time.
The [B0 and B1 rechecks](docs/results_summary.md#4-b0-and-b1-recheck)
apply these checks to the previously saved winners. The original generation
reports and timings still reflect the earlier selection criteria.

## B0: LLM without compiler remarks

`src/llm_without_remarks.py` implements independent local-Qwen trials and
`src/tsvc_benchmark.py` compiles, checks, and measures original/rewrite pairs.
The default is a preview of all 151 kernels with 5 independent rewrites each;
generation requires `--run`. Only the fastest correct rewrite per kernel is
saved, with its measured time and checksum, in one file:
`results/results_llm_no_remarks.txt`. Other candidates are discarded. The report's
`Run status` field indicates whether execution is ongoing, failed, or complete.
See [B0 workflow and review notes](docs/b0.md).

The Qwen2.5-Coder 7B Q4_K_M comparison used 65 kernels and five attempts each.

- **[Vectorization](results/vectorization_llm_no_remarks.txt)** — 3/59 eligible
  kernels (**5.08%**) newly vectorized and passed all checks. Clang
  22.1.8 already vectorized six originals on this CPU with `-march=native`.
- **[Generation](results/results_llm_no_remarks.txt)** — 168/325 attempts
  (**51.7%**) passed. 54/65 kernels (**83.1%**) had an accepted rewrite.
- **Recheck** — 44/54 saved winners passed. The five randomized inputs exposed
  errors in three previously counted successes, `s1161`, `s2251` and `s258`.

## B1: LLM with standard Clang remarks

On the same CPU and 59 eligible kernels, [B1 with base seed 583](results/vectorization_llm_b1.txt)
tied B0 at **3/59 (5.08%)**. 48/60 saved rewrites passed the checks.
[B1 with base seed 584](results/vectorization_llm_b1_s2.txt) reached **4/59
(6.78%)**, with 47/59 saved rewrites passing. The runs share four sampling seeds.

## Status (tick as you go; task IDs refer to the project plan doc)
- [ ] T0.1 LLVM/Clang installed, versions recorded above
- [ ] T0.2 TSVC_2 builds and runs unmodified
- [ ] T0.3 src/llm.py makes one successful call
- [ ] T0.4 results CSV schema agreed
- [ ] T0.5 decisions made: Option 1 vs 2, model, deadline
- [ ] T0.6 smoke test on one loop
- [ ] T1.1/T1.2 filter_loops.py run; list of non-vectorized kernels saved

## Open decisions
- Option 1 (LLM writes remark text) vs Option 2 (LLM writes the LLVM pass)
- Model and temperature
- Evaluation set size and trials per loop
- Floating-point tolerance, or integer versions of loops
