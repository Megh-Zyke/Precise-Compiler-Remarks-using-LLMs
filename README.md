# Precise compiler remarks for LLM optimization agents

Can an automatically written explanation help an LLM rewrite C loops so Clang
can vectorize them? In our EECS 583 experiment, Qwen2.5-Coder 7B succeeded on
**179 of 885 trials (20.23%)** with our revised generated remarks, compared
with **106 of 885 (11.98%)** with standard Clang remarks. That is 73 additional
successes, an increase of **8.25 percentage points** or **68.9% relative**.

## Results from 15 trials per kernel

Each row uses the same 59 eligible TSVC kernels. A success means the rewrite
passed our checks and Clang reported vectorization of a work loop in the target
function. A speedup was not required.

| Feedback supplied to Qwen | Per trial | Best of first 5 | Best of 15 |
| --- | ---: | ---: | ---: |
| B0 · No remarks | 25/885 (2.82%) | 4/59 (6.78%) | 6/59 (10.17%) |
| B1 · Standard Clang remarks | 106/885 (11.98%) | 14/59 (23.73%) | 15/59 (25.42%) |
| V1 · Initial LLM remarks | 70/885 (7.91%) | 9/59 (15.25%) | 12/59 (20.34%) |
| **V2 · Revised LLM remarks** | **179/885 (20.23%)** | **17/59 (28.81%)** | **18/59 (30.51%)** |

V1 trailed standard Clang feedback. V2 gave the remark writer the C source
line for each mapped LLVM memory access and asked for specific expressions,
distances, and fixes. Both changes were introduced together, so this run
cannot separate their effects.

### How to read the scores

- **Per trial** counts each initial rewrite once, including failed attempts.
  Up to three compiler-error repairs belong to that same trial. Each arm has
  59 × 15 = 885 eligible trials.
- **Best of 5 or 15** selects the fastest rewrite passing the initial small
  and full workload comparisons within the first 5 or all 15 attempts.
  We then count the kernel if that selected rewrite also passes the bounds
  check and vectorizes. A slower vectorized rewrite cannot rescue a faster
  winner that fails either test. Kernels with no passing candidate count as failures.
- **Why 59 kernels?** The initial [Clang screening](results/loop_status.csv)
  identified 66 candidates among 151 functions. The reference for `s317`
  timed out, leaving 65. We scored 65 × 4 × 15 = 3,900 trials. Six originals
  already vectorized on the rerun hardware (`s1232`, `s2101`, `s2102`, `s2275`,
  `s233`, and `s353`). Their 360 trials remain in the data with
  `eligible=False`, leaving 3,540 eligible trials.

The per-kernel gain over B1 was smaller than the per-trial gain. V2 added
three successful kernels under both selection rules, a relative increase of
21.4% for best of five and 20.0% for best of fifteen.

## Inspect the data

The [aggregate rates](results/qwen15_snapshot/rates.csv),
[per-kernel winners](results/qwen15_snapshot/summary.csv), and
[all 3,900 trial records](results/qwen15_snapshot/trials.csv) are a snapshot
of the completed run. The export omits local job IDs, raw response paths,
and diagnostic text. A blank success field means the original was ineligible.
A blank intermediate check can mean evaluation stopped before that step.

To verify the headline counts from the repository root using Python alone, run

```bash
python3 - <<'PY'
import csv
with open("results/qwen15_snapshot/trials.csv", newline="") as f:
    rows = list(csv.DictReader(f))
for arm in ("b0", "b1", "v1", "v2"):
    trials = [r for r in rows if r["arm"] == arm and r["eligible"] == "True"]
    wins = sum(r["success"] == "True" for r in trials)
    print(f"{arm}: {wins}/{len(trials)} ({wins / len(trials):.2%})")
PY
```

## Experiment setup

We used Qwen2.5-Coder 7B Instruct (Q4_K_M) via Ollama on one NVIDIA A40
at a time, with temperature 0.8, initial seeds 583–597, an 8,192-token
context and a 4,096-token output limit. Clang 22.1.3 compiled the kernels with
`-O3 -fstrict-aliasing -march=native`. The native CPU target can affect
which originals qualify.

All four conditions used the same [rewrite prompt](prompts/agent.txt).
B0 supplied no diagnostics. B1 supplied [Clang remarks](remarks/clang/).
V1 and V2 reused [initial](remarks/llm_v1/) and [revised](remarks/llm/)
explanations generated from LLVM Loop Access Analysis. The
[remark writer](src/remark_generater_llm.py) uses a separate
[prompt](prompts/remark_writer.txt) to describe the conflict, dependence
kind, distance, whether it crosses iterations, and a suggested fix.

The [benchmark harness](src/tsvc_benchmark.py) checks the function signature
and benchmark scaffolding, compares checksums and array contents at two
workload sizes, and requires exact integer agreement. Floating-point error
must be within `0.001 + 0.0001 × abs(original)`. A separate small run uses
Clang bounds checking. The [vectorization judge](src/vectorization_rate.py)
excludes benchmark repetition-loop headers. One vectorized work loop is
enough, even if another loop in the function remains sequential.

## What the comparison establishes

The [earlier five-attempt study](docs/results_summary.md) reported
17.7% for B1 and 24.6% for V2 across 65 kernels, averaging two runs.
It retained only selected rewrites. The new run records every trial,
allows repairs, and rechecks eligibility. Use the first-five column for
the closest comparison, keeping those differences in mind.

[Deo et al., Table 1](https://arxiv.org/html/2604.13927v1#S4) report
0.80% without remarks and 2.68% with Clang remarks at temperature 0.8.
Both studies found a gain from compiler feedback. The paper used Clang
21.1.8 and 100 trials per loop, and leaves the exact aggregation formula
unspecified. Its handwritten results are grouped by dependence type.
This run did not include [handwritten feedback](remarks/handwritten/), so
it cannot establish how much of the human-written benefit V2 recovers.

These are observed rates. Repeated trials on one kernel share the same
source and feedback. No significance test is reported here. Matching the
benchmark inputs does not prove equivalence for all inputs, and a successful
rewrite does not establish that its generated explanation was accurate.

## Explore the benchmark locally

Initialize the pinned [TSVC_2](https://github.com/UoB-HPC/TSVC_2) submodule
and preview one prompt without making a model call.

```bash
git submodule update --init
python3 -m src.llm_without_remarks --dry-run --kernels s212 --trials 1
```

See [local Qwen setup](docs/local_llm.md) and the [original B0 workflow](docs/b0.md).
The standard runners save the fastest passing rewrite. The snapshot above
comes from a separate cluster run with per-trial logging and syntax repair.
