# Precise compiler remarks for LLM optimization agents: results so far

Course project, EECS 583. Extends "AI Coding Agents Need Better Compiler Remarks" (Deo, Campanoni, McMichen; arXiv 2604.13927).

## 1. Question

Given C loops that Clang cannot vectorize:
(a) can the compiler's dependence analysis be turned into a precise remark automatically, and
(b) does an LLM agent that sees that remark produce more correct, vectorizable code than with Clang's standard remarks or none?

Hot-loop detection is out of scope.

## 2. Arms

B0, B1 and the generated remarks runs used the same Q4 agent model, prompt
template, temperature and 65 starting kernels. B0 and B1 have been rechecked
together with five randomized input sets. The generated remarks results still
use the earlier checks and CPU target.

| Arm | Feedback given to the agent | Status |
|---|---|---|
| B0 | none | 1 Q4 seed evaluated |
| B1 | Clang's standard remarks (`-Rpass-missed` / `-Rpass-analysis`) | done, 2 seeds |
| B2 | hand-written precise remarks (Sara, 7 kernels) | not run yet |
| Ours v1 | LLM-written remark, first prompt | done, 1 seed |
| Ours v2 | LLM-written remark, revised prompt and source text per access | done, 2 seeds |
| (extra) | rule-based script `remark_gen.py`, no LLM | not run, optional ablation |

"Ours" has two LLM stages: (1) the model writes a five-field remark from LLVM's Loop Access Analysis output and the loop source; (2) the agent model rewrites the loop using that remark. Stage 1 never rewrites code.

Remark format (five fields): `conflict`, `kind`, `distance`, `loop-carried`, `suggested fix`.

## 3. Setup

- Benchmark: the original TSVC_2 screening selected 66 of 151 kernels. Excluding `s317` after a reference timeout left **65 kernels** for generation.
- Toolchain: Clang and opt 22.1.8 (`-O3 -fstrict-aliasing -march=native`).
- Model: `qwen2.5-coder:7b`, Q4_K_M, context 8192, served by Ollama on a laptop through an SSH reverse tunnel.
- Agent: temperature 0.8, 5 independent rewrites per kernel, base seed 583 (second runs use 584). Each run saved the fastest rewrite that passed the original checks for each kernel.
- Remark writer: temperature 0, seed 583.
- Banned in rewrites: pragmas, intrinsics, inline asm.
- A new vectorization requires a saved rewrite that passes the checks and receives a positive Clang loop-vectorization remark for a work loop when its original did not. An eligible kernel without a saved rewrite counts as unsuccessful.

## 4. B0 and B1 recheck

All three runs used Clang 22.1.8 with the same flags on an Intel i7-11800H.
Six of the 65 originals already vectorized on this CPU (`s1232`, `s233`,
`s2275`, `s2101`, `s2102`, `s353`), leaving **59 eligible kernels** each.
All originals compiled and all required reference checks completed.

| Run | Base seed | Passed / saved rewrites | Newly vectorized / eligible | Successful kernels |
|---|---:|---:|---:|---|
| [B0, no remarks](../results/vectorization_llm_no_remarks.txt) | 583 | 44/54 | **3/59 (5.08%)** | `s235`, `s241`, `va` |
| [B1, Clang remarks](../results/vectorization_llm_b1.txt) | 583 | 48/60 | **3/59 (5.08%)** | `s2251`, `s256`, `va` |
| [B1, Clang remarks](../results/vectorization_llm_b1_s2.txt) | 584 | 47/59 | **4/59 (6.78%)** | `s2251`, `s235`, `s256`, `va` |

**B0 and B1 tied at the matched base seed of 583.** Only `va` succeeded in
both. B1 gained `s235` in the second run. B0 has no corresponding run with
base seed 584, and the two B1 runs share four sampling seeds (584 through 587).

The evaluator checks the standard small input and [five randomized sets](b0.md#randomized-inputs)
with bounds traps, followed by the full TSVC workload for survivors. It compares
the return value and output arrays, plus the last scalar passed to `dummy` in
small builds. Correctness counts cover all saved rewrites, including those
whose originals already vectorized. The reported times remain the original
generation measurements.

| Run | No saved rewrite | Failed standard small input | Failed randomized inputs | Passed all checks |
|---|---:|---:|---:|---:|
| B0, 583 | 11 | 3 | 7 | 44 |
| B1, 583 | 5 | 2 | 10 | 48 |
| B1, 584 | 6 | 1 | 11 | 47 |

The randomized checks rejected 3 of B0's 6 previously counted successes,
7 of B1's 10 at seed 583 and 9 of B1's 13 at seed 584. For example, both B1
rewrites of `s1244` split the loop so `d[i]` reads the updated `a[i+1]`.
The checksum matched, but the first randomized input exposed a different
`d[0]`. The earlier B1 scores also used a different CPU target and denominator.

### Earlier generated-remark results

These runs used 65 eligible originals and the earlier correctness checks.
Their rates cannot yet be compared directly with the B0 and B1 table above.

| Arm | Base seed 583 | Base seed 584 |
|---|---:|---:|
| Ours v1 | 9/65 (13.85%) | not run |
| Ours v2 | 16/65 (24.62%) | 16/65 (24.62%) |

- Ours v1: s2102, s212, s2275, s231, s235, s241, s244, s258, s281
- Ours v2 seed 1 and 2 both: s1113, s211, s212, s221, s222, s2251, s2275, s232, s235, s241, s244, s261, s281, s323, s482 (15 kernels); seed-dependent: s1244, s481

## 5. Quality of the LLM-written remarks

Compared against the 7 hand-written remarks (s212, s1244, s233, s244, s221, s321, s322).

v1 (first prompt): conflicts were often raw LLVM names (`%26 = load float`), the distance was always `unknown` (66 of 66 files), 45 of 66 files had `conflict: unknown`, and the fixes were generic ("Reorder the operations to avoid conflict"). Only s212 had the right conflict and kind.

v2 (revised prompt, source line text printed beside each load and store), checked on 5 kernels:

| Kernel | Conflict | Kind | Distance | Fix |
|---|---|---|---|---|
| s212 | correct | wrong (RAW, should be WAR) | correct (1) | right idea |
| s1244 | correct | wrong (RAW, should be WAR) | correct (1) | wrong array |
| s233 | right expressions | wrong (WAW, should be RAW) | unknown | copies prompt example |
| s244 | wrong | partly (WAW is one of two) | correct (1) | copies prompt example |
| s322 | wrong | wrong (WAW, should be RAW) | unknown | copies prompt example |

v2 counts over all 66 files: 46 with `distance: unknown`, 15 with `conflict: unknown`. s221 and s321 were empty in v1 (LLVM 22 reports no unsafe dependence for them); not rechecked in v2.

Conclusion: v2 remarks are better formed (source expressions, often a distance) but still often wrong about the kind. The success gain should not be attributed to correct remarks. A 7B model translating LLVM output to a precise remark is a weak link.

## 6. What the paper says

- Hand-written precise remarks: "hand-write precise remarks, providing detailed insights for why vectorization failed" (Section 4).
- Example: "assumed write-after-read dependence between a[i+1] [tsvc.c:1148:13] and a[i] [tsvc.c:1149:27]" plus a suggestion to use a temporary.
- Setup: TSVC, 151 loops, Qwen2.5-Coder 7B, Clang 21.1.8 and Intel 2025.3, temperatures 0.2, 0.8, 1.2, 100 trials per loop per configuration.
- Headline: 3.3x success rate with precise remarks (Clang 0.80% to 2.68% at T=0.8). Per-trial rates, not best-of-5.
- Principles: remarks should explain why a transformation failed (real hazard vs conservative assumption) and say where and how to fix it. Vague remarks such as NonReductionValue can be harmful. Write-after-write remarks gave only modest gains.
- No remark schema or released remarks. Our `distance` field is our own addition.
- Their percentages are not comparable to ours: their metric is per trial, ours is best-of-5.

## 7. Limitations

- Only the fastest rewrite that passed the original checks was saved. The recheck cannot select a discarded candidate or reconstruct per-trial accuracy under the new checks.
- Only 1 or 2 seeds per arm; B0 and v1 have one. No confidence intervals.
- The new B0 score excludes the three earlier successes below. Separate targeted tests also exposed each error. Passing a finite set of tests cannot prove equivalence for every input.

  | Kernel | Difference from the original | Alternate input after initialization |
  |---|---|---|
  | `s1161` | Overwrites `a[i]` on the negative branch | `a[0]=3, c[0]=-1, d[0]=2` |
  | `s2251` | Uses the previous value of `a[i]` to compute `b[i]` | Set all entries of `a` to 3, `d` and `e` to 1, and `b` and `c` to 0 |
  | `s258` | Resets the carried value to zero when `a[i] <= 0` | `a[0]=1, a[1]=-1, d[0]=2, c[1]=1, d[1]=0` |

  With 320 iterations, `LEN_1D=320` and `LEN_2D=40`, each pair produced different checksums and array outputs. These spot checks only covered the three listed rewrites.
- The remark-writer prompt was revised once after v1, and the 7 hand-written kernels were looked at during that revision, so accuracy numbers on those 7 are slightly optimistic. The revised prompt includes example fixes that the model sometimes copies.
- Q4 model (not the FP16 model used for earlier B0 runs); Clang 22.1.8 (newer than the paper's 21.1.8); s317 excluded; `va` may be a memcpy idiom artifact.
- B2 covers only 7 kernels and its authorship is unconfirmed (to ask Sara).
- Remark writing happens outside the compiler as post-processing of LLVM's analysis output; moving it inside LLVM is future work.

## 8. Remaining work

1. Recheck the generated remarks runs on the B0/B1 CPU target with the same randomized checks. Evaluate a second B0 run when available.
2. Review the remaining successes by hand, including whether the copy in `va` produces a meaningful improvement.
3. B2: ask Sara how the 7 remarks were made, run `--arm b2` on those kernels.
4. Optional ablation: rule-based remarks (`--arm ours`).
5. Report and slides.

## 9. Files

- Code: `src/remark_generater_llm.py` (remark writer), `src/llm_with_remarks.py` (agent runner, `--arm b1|b2|ours|ours_llm`), `src/vectorization_rate.py` (judge), `src/filter_loops.py` (loop status and Clang remarks).
- Prompts: `prompts/remark_writer.txt`, `prompts/agent.txt`.
- Remarks: `remarks/clang/`, `remarks/handwritten/`, `remarks/generated/` (rule-based), `remarks/llm_v1/`, `remarks/llm/` (v2).
- B0 reports include the [merged Q4 rewrites](../results/results_llm_no_remarks.txt), [original winner timings](../results/tsvc_llm_no_remarks.txt) and [evaluation](../results/vectorization_llm_no_remarks.txt). The per-kernel inputs are in `results/b0_parts/`.
- Other reports: `results/results_llm_*_merged.txt` (rewrites), `results/vectorization_*.txt` (judging), `results/ours_parts*`, `results/b1_parts*` (per-kernel runs).
