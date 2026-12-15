# Precise compiler remarks for LLM optimization agents (EECS 583)

Question: how much of the gain from hand-written precise compiler remarks does an
LLM-generated remark recover, when an LLM agent rewrites loops so Clang vectorizes them?

## Arms (same agent, prompt, model, temperature, loops in every arm)
- B0: no remarks
- B1: Clang's standard remarks
- B2 uses [seven existing reference remarks and 58 AI-authored drafts](remarks/handwritten/README.md). Report their provenance separately.
- B3 (Ours) uses `--arm ours_llm`. An LLM writes precise remarks from LLVM Loop Access Analysis and the loop source. See `remarks/llm_v1/` and `remarks/llm/` (v2). The rule-based `remarks/generated/` is a separate experiment.

## Quick start

From the repository root, initialize the pinned TSVC benchmark and preview
the prompt for one kernel. The preview uses Python 3 and requires no model.

```sh
git submodule update --init third_party/TSVC_2
python3 -m src.llm_with_remarks --arm b2 --dry-run --kernels s212
```

For inference, use [local Qwen with Ollama](docs/local_llm.md) and a
POSIX-compatible Clang toolchain. The Q4 runs used Qwen2.5-Coder 7B,
Clang 22.1.8 and `-O3 -fstrict-aliasing -march=native`. Keep the same
CPU target across arms. The local runner requires no Anthropic key.

## Correctness checks across all arms

B0, B1, B2 and both generated-remark modes now require each rewrite to pass
the standard small input, **five reproducible randomized inputs**, and the
full TSVC workload. The [saved-winner evaluator](src/vectorization_rate.py)
uses the same checks. Only the full workload contributes to the reported time.
The [B0, B1 and B3 rechecks](docs/results_summary.md#4-b0-b1-and-b3-recheck)
apply these checks to the previously saved winners. The original generation
reports and timings still reflect the earlier selection criteria.

## Per-trial comparison

New runs screen the same 65 kernels with Clang for B0, B1, B2 and B3.
They skip originals that already vectorize and sample **100 rewrites per
eligible kernel at temperature 0.8**. Each kernel's rate is the number of
correct, vectorized rewrites divided by all attempts. The overall rate is
the mean of these rates, including zeros. The fastest correct code is saved
separately within each report, even if it did not vectorize. See the
[pilot and run commands](docs/b0.md#running-the-four-arms).

## B2 results with 100 trials per kernel

Clang 22.1.8 on the AMD EPYC 7J13 left all 65 originals eligible.
**1,591 of 6,500 attempts (24.48%)** passed the checks and newly vectorized
a work loop. In total, 4,128 attempts (63.51%) passed the checks and 36 kernels
had at least one successful vectorization.

The seven original reference files yielded **99/700 (14.14%)**. The 58
AI-authored drafts yielded **1,492/5,800 (25.72%)** on different kernels.
See the [summary](results/b2/B2_summary.txt), [per-kernel CSV](results/b2/B2_by_kernel.csv)
and [fastest passing rewrites](results/b2/trials_b2_100_seed583.txt).

The B0, B1 and B3 results below score only the fastest passing rewrite from
five attempts on a different CPU. Direct comparisons with B2 require matched
100-trial runs.

## B0: LLM without compiler remarks

`src/llm_without_remarks.py` implements independent local-Qwen trials and
`src/tsvc_benchmark.py` compiles, checks, and measures original/rewrite pairs.
The default is a preview. Generation requires `--run`. Use `--all-kernels`
to select all 151 for B0. The original five-attempt report is
`results/results_llm_no_remarks.txt`. The report's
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

## B3 (Ours) with LLM-generated remarks

At base seed 583, [v1](results/vectorization_ours_v1.txt) newly vectorized
**4/59 (6.78%)** eligible kernels and [v2](results/vectorization_ours_v2.txt)
reached **9/59 (15.25%)**. At seed 584, [v2](results/vectorization_ours_v2_s2.txt)
scored **8/59 (13.56%)** on the same checks. A separate negative-input test
exposed a missing early exit in `s481`, leaving **7/59 (11.86%)** for that
run if the known error is excluded. See the [comparison on the seven kernels
with handwritten remarks](docs/results_summary.md#handwritten-subset).

## Next steps

Run B0, B1 and B3 with the same 100-trial settings and CPU target as B2,
review the AI-authored B2 references and
validate successful rewrites. See [results and limitations](docs/results_summary.md).
