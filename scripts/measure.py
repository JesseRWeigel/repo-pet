#!/usr/bin/env python3
"""Time repo-pet end to end and fail if the median is over budget.

This is deliberately separate from the test suite's timing assertion. It builds its own
repository, times the real process from the outside with a stopwatch that shares no code
with the tool, and prints the numbers it measured so a reader can see them rather than
being told they were fine.

usage: measure.py [--files N] [--runs N] [--budget-ms N]
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("REPO_PET_BIN") or os.path.join(HERE, "..", "repo-pet")


def build_repo(root, files):
    repo = os.path.join(root, "measured")
    os.makedirs(repo)
    env = git_env(root)
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/feature"], cwd=repo, env=env, check=True)
    per_dir = 25
    for i in range(files):
        d = os.path.join(repo, "src", "d%03d" % (i // per_dir))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "f%03d.txt" % (i % per_dir)), "w") as fh:
            fh.write("line\n" * 40)
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=repo, env=env, check=True)
    return repo


def git_env(root):
    env = dict(os.environ)
    home = os.path.join(root, "home")
    os.makedirs(home, exist_ok=True)
    env.update({
        "HOME": home,
        "GIT_CONFIG_GLOBAL": os.path.join(home, "absent"),
        "GIT_CONFIG_SYSTEM": os.path.join(home, "absent"),
        "GIT_AUTHOR_NAME": "Measure", "GIT_AUTHOR_EMAIL": "measure@example.com",
        "GIT_COMMITTER_NAME": "Measure", "GIT_COMMITTER_EMAIL": "measure@example.com",
        "GIT_CEILING_DIRECTORIES": root,
        "REPO_PET_HOME": os.path.join(home, "petstate"),
        "NO_COLOR": "1",
    })
    env.pop("XDG_CACHE_HOME", None)
    return env


def time_runs(repo, env, ttl_ms, runs):
    env = dict(env)
    env["REPO_PET_TTL_MS"] = str(ttl_ms)
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, BIN, "--dir", repo],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        )
        samples.append((time.perf_counter() - start) * 1000.0)
        if proc.returncode != 0 or not proc.stdout.strip():
            sys.stderr.write(
                "measure: repo-pet exited %d with output %r, refusing to time a broken tool\n"
                % (proc.returncode, proc.stdout)
            )
            return None
    samples.sort()
    return samples


def report(label, samples):
    median = samples[len(samples) // 2]
    print("  %-22s median %6.1f ms   min %6.1f   max %6.1f" % (label, median, samples[0], samples[-1]))
    return median


def main(argv):
    files, runs, budget = 200, 25, 50.0
    i = 0
    while i < len(argv):
        if argv[i] == "--files":
            files = int(argv[i + 1]); i += 1
        elif argv[i] == "--runs":
            runs = int(argv[i + 1]); i += 1
        elif argv[i] == "--budget-ms":
            budget = float(argv[i + 1]); i += 1
        i += 1

    root = tempfile.mkdtemp(prefix="repo-pet-measure-")
    try:
        repo = build_repo(root, files)
        env = git_env(root)
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=repo, env=env, stdout=subprocess.PIPE, check=True
        ).stdout.decode().splitlines()
        if len(tracked) != files:
            sys.stderr.write("measure: expected %d tracked files, got %d\n" % (files, len(tracked)))
            return 1
        print("  repository: %d tracked files, %d runs each" % (len(tracked), runs))

        cold = time_runs(repo, env, 0, runs)
        warm = time_runs(repo, env, 60000, runs)
        if cold is None or warm is None:
            return 1
        cold_median = report("cold, cache disabled", cold)
        warm_median = report("warm, cache hit", warm)

        over = []
        if cold_median >= budget:
            over.append("cold median %.1f ms" % cold_median)
        if warm_median >= budget:
            over.append("warm median %.1f ms" % warm_median)
        if over:
            sys.stderr.write(
                "measure: over the %.0f ms budget: %s\n" % (budget, ", ".join(over))
            )
            return 1
        print("  budget %.0f ms, worst median %.1f ms" % (budget, max(cold_median, warm_median)))
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
