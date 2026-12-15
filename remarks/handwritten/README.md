# B2 remark provenance

The B2 harness reads every matching kernel text file in this directory.
The default selection now covers the same 65 kernels as the Q4 comparison.
Report the two groups separately when evaluating human expertise.

- The seven pre-existing remarks are `s212`, `s1244`, `s221`, `s233`, `s244`, `s321` and `s322`. Their review notes are in [handwritten_categories.csv](../../results/handwritten_categories.csv).
- The other 58 files are AI-authored drafts by Codex. They have not received independent expert review. The author had access to prior experiment results, including examples of incorrect rewrites. Treat the combined run as a mixed-source comparison.

The drafts use [TSVC source](../../third_party/TSVC_2/src/tsvc.c), [saved Clang diagnostics](../clang/) and [recorded LLVM Loop Access Analysis findings](../../results/dependence_coverage.csv). Dependence classifications and suggested changes include source-level reasoning. A safe memory report can coexist with a scalar recurrence or a cost-model decision. Locations identify expressions by line and column in the pinned C source.

To preview just the original subset, use this command from the project root.

```sh
python -m src.llm_with_remarks --arm b2 --dry-run --kernels s212 s1244 s221 s233 s244 s321 s322
```
