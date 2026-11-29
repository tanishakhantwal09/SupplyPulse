"""Copy finished run results from experiments/runs/ (git-ignored) into experiments/results/ (tracked).

Refuses any file whose configuration says git_dirty is not False, or whose commit is not the current
HEAD, so every committed result can be traced to clean, committed code.

Run:  python3 -m experiments.promote_results NAME [NAME ...]     (NAME = file name in experiments/runs/)
"""
import argparse
import shutil

from experiments import common


def check(path):
    cfg = common.read_result_file(path)["config"]
    head = common._git("rev-parse", "HEAD")
    problems = []
    if cfg.get("git_dirty") is not False:
        problems.append(f"git_dirty is {cfg.get('git_dirty')!r} ({cfg.get('git_dirty_files')})")
    if cfg.get("git_commit") != head:
        problems.append(f"commit {cfg.get('git_commit')} is not HEAD {head}")
    return problems


def promote(names, runs_dir=common.RUNS_DIR, results_dir=common.RESULTS_DIR):
    bad = {n: check(runs_dir / n) for n in names}
    bad = {n: p for n, p in bad.items() if p}
    if bad:
        raise SystemExit("not promoted:\n" + "\n".join(f"  {n}: {'; '.join(p)}" for n, p in bad.items()))
    results_dir.mkdir(parents=True, exist_ok=True)
    for n in names:
        shutil.copy2(runs_dir / n, results_dir / n)
        print(f"promoted {n}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="+")
    promote(p.parse_args(argv).names)


if __name__ == "__main__":
    main()
