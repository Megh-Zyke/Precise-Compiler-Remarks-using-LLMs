import argparse
import re

from . import config
from . import llm_without_remarks as runner

ARM_DIRS = {"b1": "clang", "b2": "handwritten", "ours": "generated", "ours_llm": "llm"}


def main(argv=None):
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--arm", choices=sorted(ARM_DIRS), required=True,
                     help="b1 = Clang remarks, b2 = hand-written, ours = generated")
    known, rest = pre.parse_known_args(argv)
    arm = known.arm
    folder = config.ROOT / "remarks" / ARM_DIRS[arm]

    # Prompt: same as B0, but {FEEDBACK} is the kernel's remark file.
    def make_prompt(source, template):
        match = re.search(r"\breal_t\s+(\w+)\s*\(", source)
        if not match:
            raise ValueError("Could not find the kernel name in its source")
        remark = (folder / f"{match.group(1)}.txt").read_text(encoding="utf-8").strip()
        source = runner.benchmark.mask_c(source, comments_only=True)
        return template.format(LOOP_SOURCE=source, FEEDBACK=remark)

    # Kernels: only those that have a remark file for this arm.
    original_select = runner.select_kernels

    def select_kernels(status_file, **kwargs):
        names = original_select(status_file, **kwargs)
        have = [k for k in names if (folder / f"{k}.txt").exists()]
        skipped = [k for k in names if k not in have]
        if skipped:
            print(f"Skipping {len(skipped)} kernels with no {arm} remark in {folder.name}/")
        if not have:
            raise SystemExit(f"No {arm} remarks found for the selected kernels")
        return have

    runner.make_prompt = make_prompt
    runner.select_kernels = select_kernels

    # Separate output file per arm (the runner never overwrites existing files).
    if "--output" not in rest:
        rest += ["--output", str(config.ROOT / "results" / f"results_llm_{arm}.txt")]
    return runner.main(rest)


if __name__ == "__main__":
    raise SystemExit(main())