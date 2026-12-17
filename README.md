# Precise compiler remarks for LLM optimization agents (EECS 583)

Can LLM-generated feedback help Qwen rewrite C loops so Clang can vectorize
them? In the [15-trial experiment](#15-trial-experiment), revised LLM remarks
raised success from **11.98% with Clang remarks to 20.23%**. We still need
matched runs to measure how much of the benefit of human feedback they recover.

## Feedback conditions

- B0: no remarks
- B1: Clang's standard remarks
- B2 uses [seven existing reference remarks and 58 AI-authored drafts](remarks/handwritten/README.md). Report their provenance separately.
- B3 (Ours) uses `--arm ours_llm`. An LLM writes precise remarks from LLVM Loop Access Analysis and the loop source. See `remarks/llm_v1/` and `remarks/llm/` (v2). The rule-based `remarks/generated/` is a separate experiment.

## Quick start

Check the [requirements](#requirements) below. From the repository root,
initialize the pinned TSVC benchmark and preview one prompt without a model.

```sh
git submodule update --init third_party/TSVC_2
python3 -m src.llm_with_remarks --arm b2 --dry-run --kernels s212
```

For inference, use [local Qwen with Ollama](docs/local_llm.md) and a
POSIX-compatible Clang toolchain. The Q4 runs used Qwen2.5-Coder 7B,
Clang 22.1.8 and `-O3 -fstrict-aliasing -march=native`. Keep the same
CPU target across arms. The local runner requires no Anthropic key.

## Build and run

The Python runners compile each original and rewritten C kernel in a temporary
directory, linking it with TSVC's `common.c`, `dummy.c` and the math library.
There is no separate Python build or LLVM plugin to install. To check the
compiler and linker without running a model, build the original benchmark
from the repository root. Use `clang` in place of `clang-22` if your LLVM 22
installation uses unversioned commands.

```sh
export CC_BIN="$(command -v clang-22)"
src=third_party/TSVC_2/src
mkdir -p results/raw
"$CC_BIN" -O3 -fstrict-aliasing -march=native -I "$src" \
  "$src/tsvc.c" "$src/common.c" "$src/dummy.c" -lm -o results/raw/tsvc
```

A successful build creates `results/raw/tsvc`. The runners build their own
test executables, so this standalone check is optional.

For a one-trial B3 V2 run using the included remarks, start `ollama serve`
in a separate terminal if needed. Run generated C in an isolated environment.

```sh
ollama pull qwen2.5-coder:7b
export OLLAMA_NUM_CTX=8192
python3 -m src.llm_with_remarks --arm ours_llm --run --kernels s212 \
  --trials 1 --output results/raw/s212_b3.txt
```

Choose a new output filename for each run. For the full experiments, see
[the four 100-trial commands](docs/b0.md#running-the-four-arms) or
[the 15-trial runner](#rerun-the-15-trial-experiment).

## Generate Clang and LLVM-based remarks

The repository includes saved remarks. Skip this section to reproduce runs
with those inputs. To inspect B3 V2 without changing files, use the Clang
path from the build step and a matching LLVM `opt` executable.

```sh
export LLVM_CC="$CC_BIN"
export OPT_BIN="$(command -v opt-22)"  # use opt for unversioned LLVM
python3 -m src.remark_generater_llm --dry-run --kernels s212
```

The preview compiles TSVC to LLVM IR with debug information, runs
`opt -passes='print<access-info>'`, and prints the source and annotated
Loop Access Analysis sent to the remark writer. It makes no model calls.

To regenerate feedback on your machine, use a separate checkout if you want
to preserve the committed experiment inputs. The first command rewrites
`results/loop_status.csv` and B1 diagnostics in `remarks/clang/`. The second
uses Ollama to generate missing V2 files in `remarks/llm/`.

```sh
python3 -m src.filter_loops
python3 -m src.remark_generater_llm --run
```

Existing V2 files are skipped. To deliberately replace one, run
`python3 -m src.remark_generater_llm --run --kernels s212 --force`.
Use the same command without `--kernels s212` to replace all selected V2
remarks. The original V1 files remain in `remarks/llm_v1/`.

## Current evaluation protocol

B0, B1, B2 and both generated-remark modes now require each rewrite to pass
the standard small input, **five reproducible randomized inputs**, and the
full TSVC workload. The [saved-winner evaluator](src/vectorization_rate.py)
uses the same checks. Only the full workload contributes to the reported time.
The [B0, B1 and B3 rechecks](docs/results_summary.md#4-b0-b1-and-b3-recheck)
apply these checks to the previously saved winners. The original generation
reports and timings still reflect the earlier selection criteria.

### Per-trial scoring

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

B2 used a different CPU and trial budget from the studies below. The
15-trial experiment also predates the randomized checks. Comparing 24.48%
with 20.23% directly would mix these differences with the effect of feedback.

## 15-trial experiment

V1 and V2 are the two versions of B3. This cluster run used the original
TSVC inputs and allowed syntax repairs. It did not use the five randomized
inputs in the current protocol.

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

### Rerun the 15-trial experiment

Use the [dedicated runner](experiments/qwen15/run.py) from the repository
root on a POSIX system with Python 3.10+, Clang and Ollama. Start
`ollama serve` in another terminal if needed. Use an isolated environment
because the benchmark compiles and executes model-generated C.

```bash
git submodule update --init third_party/TSVC_2
ollama pull qwen2.5-coder:7b
export CC_BIN=clang  # or the path to Clang 22.1.3
python3 -m experiments.qwen15.run --run --limit 1
python3 -m experiments.qwen15.run --status
python3 -m experiments.qwen15.run --run
```

The last command resumes the pilot and runs all remaining trials. Repeat
it after an interruption. Use `--status` in another terminal to monitor
progress. The runner caches responses, diagnostics and trial results under
`results/raw/qwen15/` and updates `trials.csv`, `summary.csv` and `rates.csv`.
Use the same `--output DIR` on each command to choose a different directory.
Start a fresh directory when changing hardware, compiler or inputs.

The runner checks the original model digest and uses the [65 original
kernels](experiments/qwen15/kernels.txt) and existing remarks. A changed
Ollama tag requires the original model digest. No scheduler or API key is
needed. Hardware and timing can affect eligibility and winner selection.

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

V2 produced 73 more successful trials than B1, a gain of 8.25 percentage
points (68.9% relative). At the kernel level, V2 added
three successful kernels under both selection rules, a relative increase of
21.4% for best of five and 20.0% for best of fifteen.

### Inspect the data

The [aggregate rates](results/qwen15_snapshot/rates.csv),
[per-kernel winners](results/qwen15_snapshot/summary.csv), and
[all 3,900 trial records](results/qwen15_snapshot/trials.csv) are a snapshot
of the completed run. The export omits local job IDs, raw response paths,
and diagnostic text. A blank success field means the original was ineligible.
A blank intermediate check can mean evaluation stopped before that step.

To verify the three columns in table order, run this from the repository root.

```bash
python3 - <<'END'
import csv
from pathlib import Path

def eligible(filename):
    with (Path("results/qwen15_snapshot") / filename).open(newline="") as f:
        return [r for r in csv.DictReader(f) if r["eligible"] == "True"]

trials = eligible("trials.csv")
kernels = eligible("summary.csv")
for arm in ("b0", "b1", "v1", "v2"):
    scores = []
    for rows, field in [(trials, "success"), (kernels, "success_5"), (kernels, "success_15")]:
        results = [r[field] for r in rows if r["arm"] == arm]
        scores.append(f"{results.count('True')}/{len(results)}")
    print(arm, *scores)
END
```

### Cluster setup and checks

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

The [benchmark harness used for this run](https://github.com/Megh-Zyke/Precise-Compiler-Remarks-using-LLMs/blob/da8d503/src/tsvc_benchmark.py) checked the function signature
and benchmark scaffolding, compared checksums and array contents at two
workload sizes, and required exact integer agreement. Floating-point error
must be within `0.001 + 0.0001 × abs(original)`. A separate small run uses
Clang bounds checking. The [vectorization judge](src/vectorization_rate.py)
excludes benchmark repetition-loop headers. One vectorized work loop is
enough, even if another loop in the function remains sequential.

### Limits of the comparison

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

## Historical five-attempt runs

These results count the fastest passing rewrite per kernel, rechecked
with randomized inputs. The first-five column above uses a different
run and the earlier correctness checks.

### B0 without compiler remarks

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

### B1 with standard Clang remarks

On the same CPU and 59 eligible kernels, [B1 with base seed 583](results/vectorization_llm_b1.txt)
tied B0 at **3/59 (5.08%)**. 48/60 saved rewrites passed the checks.
[B1 with base seed 584](results/vectorization_llm_b1_s2.txt) reached **4/59
(6.78%)**, with 47/59 saved rewrites passing. The runs share four sampling seeds.

### B3 with LLM-generated remarks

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

## Requirements

- **Environment:** Linux or a POSIX environment such as Ubuntu under WSL,
  Git with submodule support, and Python 3.10 or newer.
- **C builds:** Clang 22, a system linker, C development headers and the
  standard math library (for example, Ubuntu's `build-essential` package).
- **B3 remark generation:** LLVM 22's `opt` from the same toolchain as Clang.
  Runs using saved remarks do not invoke `opt`.
- **Local inference:** [Ollama](https://ollama.com/download) and
  `qwen2.5-coder:7b` (Q4_K_M, about 4.7 GB for the model download).
  Prompt previews work without Ollama.

The local Qwen runners use the Python standard library. The `anthropic`
package in `requirements.txt` is only for the optional Anthropic backend.
