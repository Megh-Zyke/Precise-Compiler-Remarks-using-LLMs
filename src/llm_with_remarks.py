import argparse

from . import config
from . import llm_without_remarks as runner

ARM_DIRS = {"b1": "clang", "b2": "handwritten", "ours": "generated", "ours_llm": "llm"}


def main(argv=None):
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--arm", choices=sorted(ARM_DIRS), required=True,
                     help="b1 = Clang, b2 = reference remarks, ours = rules, ours_llm = B3")
    known, rest = pre.parse_known_args(argv)
    arm = known.arm
    folder = config.ROOT / "remarks" / ARM_DIRS[arm]

    return runner.main(rest, arm=arm, folder=folder)


if __name__ == "__main__":
    raise SystemExit(main())
