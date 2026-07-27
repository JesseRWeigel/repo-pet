#!/usr/bin/env python3
"""Compare the docs page's mood ladder against the Python one.

docs/index.html reimplements the ladder in JavaScript so the page can be interactive
offline. Two implementations of the same rules will drift, and a mood reference that
disagrees with the tool is worse than no reference, so this closes the loop:
check_page.mjs drives the real page in a real browser, records its verdict for several
hundred random repository states, and this script recomputes every one of them with the
shipping Python code.

The Python side deliberately goes through `parse_status`, building the porcelain v2 text
that git would have produced, rather than adding up the file counts itself. Reusing the
page's own arithmetic to check the page would inherit whatever the page got wrong.
"""

import importlib.util
import json
import os
import sys
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("REPO_PET_BIN") or os.path.join(HERE, "..", "repo-pet")

_loader = SourceFileLoader("repo_pet_mod", BIN)
petmod = importlib.util.module_from_spec(importlib.util.spec_from_loader("repo_pet_mod", _loader))
_loader.exec_module(petmod)

FAKE_SHA = "0123456789abcdef0123456789abcdef01234567"


def porcelain(sig):
    """Rebuild the `git status --porcelain=v2 --branch` text these signals imply."""
    lines = []
    lines.append("# branch.oid " + (FAKE_SHA if sig["has_commits"] else "(initial)"))
    lines.append("# branch.head " + ("(detached)" if sig["detached"] else "feature"))
    if sig["ahead"] or sig["behind"]:
        lines.append("# branch.upstream origin/main")
        lines.append("# branch.ab +%d -%d" % (sig["ahead"], sig["behind"]))
    for i in range(sig["staged"]):
        lines.append("1 M. N... 100644 100644 100644 %s %s staged%02d.txt" % (FAKE_SHA, FAKE_SHA, i))
    for i in range(sig["unstaged"]):
        lines.append("1 .M N... 100644 100644 100644 %s %s unstaged%02d.txt" % (FAKE_SHA, FAKE_SHA, i))
    for i in range(sig["untracked"]):
        lines.append("? untracked%02d.txt" % i)
    for i in range(sig["conflicts"]):
        lines.append(
            "u UU N... 100644 100644 100644 100644 %s %s %s conflict%02d.txt"
            % (FAKE_SHA, FAKE_SHA, FAKE_SHA, i)
        )
    return "\n".join(lines) + "\n"


def python_mood(page_signals):
    sig = petmod.parse_status(porcelain(page_signals))
    sig["has_commits"] = page_signals["has_commits"]
    sig["detached"] = page_signals["detached"]
    sig["in_progress"] = page_signals["in_progress"]
    sig["rewritten"] = page_signals["rewritten"]
    sig["on_default"] = page_signals["on_default"]
    sig["stash"] = page_signals["stash"]
    sig["tests"] = page_signals["tests"]
    sig["age"] = page_signals["age"]
    return sig, petmod.classify(sig, petmod.thresholds())


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: crosscheck_page.py <verdicts.json>\n")
        return 2
    with open(argv[0], encoding="utf-8") as fh:
        records = json.load(fh)
    if not records:
        sys.stderr.write("crosscheck: the verdict file is empty, nothing was compared\n")
        return 1

    mismatches = []
    for record in records:
        page_signals = record["signals"]
        sig, mood = python_mood(page_signals)
        if mood != record["mood"]:
            mismatches.append((record["mood"], mood, page_signals, sig["dirty"]))

    counts = {}
    for record in records:
        counts[record["mood"]] = counts.get(record["mood"], 0) + 1

    print("crosschecked %d states from the browser against the Python classifier" % len(records))
    print("moods seen: " + ", ".join("%s=%d" % kv for kv in sorted(counts.items())))

    # A comparison that only ever saw one or two moods would agree trivially.
    if len(counts) < 18:
        sys.stderr.write(
            "crosscheck: only %d distinct moods in the sample, that is too narrow to trust\n"
            % len(counts)
        )
        return 1

    if mismatches:
        sys.stderr.write("crosscheck: %d disagreement(s) between the page and the tool\n" % len(mismatches))
        for page_mood, py_mood, signals, dirty in mismatches[:10]:
            sys.stderr.write(
                "  page said %-10s python said %-10s dirty=%d signals=%s\n"
                % (page_mood, py_mood, dirty, json.dumps(signals, sort_keys=True))
            )
        return 1

    print("the page and the tool agree on every state")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
