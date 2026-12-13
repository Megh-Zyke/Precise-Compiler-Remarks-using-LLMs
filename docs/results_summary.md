# Precise compiler remarks for LLM optimization agents: results so far

Course project, EECS 583. Extends "AI Coding Agents Need Better Compiler Remarks" (Deo, Campanoni, McMichen; arXiv 2604.13927).

## 1. Question

Given C loops that Clang cannot vectorize:
(a) can the compiler's dependence analysis be turned into a precise remark automatically, and
(b) does an LLM agent that sees that remark produce more correct, vectorizable code than with Clang's standard remarks or none?

Hot-loop detection is out of scope.

## 2. Arms

All arms use the same agent model, prompt template, temperature, kernels and checks. Only the feedback text differs.

| Arm | Feedback given to the agent | Status |
|---|---|---|
| B0 | none | done, 1 seed (2nd seed running) |
| B1 | Clang's standard remarks (`-Rpass-missed` / `-Rpass-analysis`) | done, 2 seeds |
| B2 | hand-written precise remarks (Sara, 7 kernels) | not run yet |
| Ours v1 | LLM-written remark, first prompt | done, 1 seed |
| Ours v2 | LLM-written remark, revised prompt and source text per access | done, 2 seeds |
| (extra) | rule-based script `remark_gen.py`, no LLM | not run, optional ablation |

"Ours" has two LLM stages: (1) the model writes a five-field remark from LLVM's Loop Access Analysis output and the loop source; (2) the agent model rewrites the loop using that remark. Stage 1 never rewrites code.

Remark format (five fields): `conflict`, `kind`, `distance`, `loop-carried`, `suggested fix`.

## 3. Setup

- Benchmark: TSVC_2, 151 kernels. 66 are not vectorized by Clang; `s317` is excluded (its reference run times out), leaving **65 kernels**.
- Toolchain: Clang and opt 22.1.8 (`-O3 -fstrict-aliasing -march=native`).
- Model: `qwen2.5-coder:7b`, Q4_K_M, context 8192, served by Ollama on a laptop through an SSH reverse tunnel.
- Agent: temperature 0.8, 5 independent rewrites per kernel, base seed 583 (second runs use 584). The fastest correct rewrite is saved per kernel.
- Remark writer: temperature 0, seed 583.
- Banned in rewrites: pragmas, intrinsics, inline asm.
- Metric: a kernel is a success if the saved best-of-5 rewrite (a) passes a bounds-trapping small-workload check, (b) passes full-workload checksum and array differential checks, and (c) Clang now emits a positive vectorization remark for it.
- Success rate = successes / 65 originals not vectorized.

## 4. Results (newly vectorized kernels out of 65)

| Arm | Seed 1 | Seed 2 | Mean |
|---|---|---|---|
| B0 (no remarks) | 2 (3.1%) | pending | n/a |
| B1 (Clang remarks) | 10 (15.4%) | 13 (20.0%) | 11.5 (17.7%) |
| Ours v1 | 9 (13.8%) | not run | n/a |
| Ours v2 | 16 (24.6%) | 16 (24.6%) | 16 (24.6%) |

Winning kernels:
- B0: s235, s321
- B1 seed 1: s1244, s211, s2251, s232, s241, s256, s258, s261, s323, va
- Ours v1: s2102, s212, s2275, s231, s235, s241, s244, s258, s281
- Ours v2 seed 1 and 2 both: s1113, s211, s212, s221, s222, s2251, s2275, s232, s235, s241, s244, s261, s281, s323, s482 (15 kernels); seed-dependent: s1244, s481
- B1 won in both seeds: the 10 above; seed-dependent: s212, s235, s292

Exact two-sided sign tests on kernels where two arms differ (seed 1 unless stated):
- B1 vs B0: 10 vs 2, p about 0.04
- v2 vs B0: 15 vs 1, p about 0.0005
- v2 vs B1: 9 vs 3, p = 0.146 (seed 1); 8 vs 5, p = 0.581 (seed 2)
- v2 vs v1: 9 vs 3, p about 0.15

Reading: every kind of remark clearly beats no remarks. v2 is ahead of B1 in both seeds (16 vs 10 and 13), but the difference is not statistically established with this sample. v2's win list is more stable across seeds (15 of 16 repeat) than B1's.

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

- Best-of-5 metric: only the fastest correct rewrite is saved, so no per-trial rates.
- Only 1 or 2 seeds per arm; B0 and v1 have one. No confidence intervals.
- Weak correctness check on some kernels: an early example (s116) had a rewrite that changed the computation yet passed, because the checksum (32000 = LEN_1D) shows the arrays are all ones. Success counts may include wrong rewrites. s221 was hand-checked and is valid. The other winners still need review.
- The remark-writer prompt was revised once after v1, and the 7 hand-written kernels were looked at during that revision, so accuracy numbers on those 7 are slightly optimistic. The revised prompt includes example fixes that the model sometimes copies.
- Q4 model (not the FP16 model used for earlier B0 runs); Clang 22.1.8 (newer than the paper's 21.1.8); s317 excluded; `va` may be a memcpy idiom artifact.
- B2 covers only 7 kernels and its authorship is unconfirmed (to ask Sara).
- Remark writing happens outside the compiler as post-processing of LLVM's analysis output; moving it inside LLVM is future work.

## 8. Remaining work

1. Merge and judge B0 seed 2; add to the table.
2. Review winning rewrites by hand (v2-only: s1113, s212, s222, s2275, s235, s244, s281, s482; plus B1 winners va, s256, s258).
3. B2: ask Sara how the 7 remarks were made, run `--arm b2` on those kernels.
4. Optional ablation: rule-based remarks (`--arm ours`).
5. Report and slides.

## 9. Files

- Code: `src/remark_generater_llm.py` (remark writer), `src/llm_with_remarks.py` (agent runner, `--arm b1|b2|ours|ours_llm`), `src/vectorization_rate.py` (judge), `src/filter_loops.py` (loop status and Clang remarks).
- Prompts: `prompts/remark_writer.txt`, `prompts/agent.txt`.
- Remarks: `remarks/clang/`, `remarks/handwritten/`, `remarks/generated/` (rule-based), `remarks/llm_v1/`, `remarks/llm/` (v2).
- Reports: `results/results_llm_*_merged.txt` (rewrites), `results/vectorization_*.txt` (judging), `results/ours_parts*`, `results/b1_parts*` (per-kernel runs).
