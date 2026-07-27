#!/usr/bin/env python3
"""Write a deliberately broken copy of repo-pet, so verify.sh can prove its tests bite.

A verify command that passes on a broken implementation is the default failure mode, so
this exists to break the two things the whole tool rests on and check that the suite
notices:

  always-clean   the state reader reports every work tree as clean
  one-mood       the classifier ignores the repository and always answers "fed"

Every substitution below is anchored on exact text and raises if the anchor is missing.
A mutant that quietly failed to mutate would make the attack pass without attacking
anything, which is the same false green the mutation is here to rule out.

usage: mutate.py <always-clean|one-mood> <source> <destination>
"""

import re
import sys

MUTANTS = {}


def anchored(body, old, new, label):
    if body.count(old) != 1:
        raise SystemExit(
            "mutate: anchor for %s matched %d times, expected exactly 1:\n%s"
            % (label, body.count(old), old)
        )
    return body.replace(old, new)


def always_clean(body):
    """parse_status insists the work tree is clean no matter what git said."""
    return anchored(
        body,
        """        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "conflicts": conflicts,
        "dirty": staged + unstaged + untracked + conflicts,""",
        """        "staged": 0,
        "unstaged": 0,
        "untracked": 0,
        "conflicts": 0,
        "dirty": 0,""",
        "always-clean",
    )


def one_mood(body):
    """classify stops reading the repository and answers the same thing every time."""
    pattern = re.compile(
        r"( *# --- classify-start.*?\n)(.*?)( *# --- classify-end ---\n)",
        re.DOTALL,
    )
    matches = pattern.findall(body)
    if len(matches) != 1:
        raise SystemExit("mutate: expected 1 classify block, found %d" % len(matches))
    return pattern.sub(lambda m: m.group(1) + '    return "fed"\n' + m.group(3), body)


MUTANTS["always-clean"] = always_clean
MUTANTS["one-mood"] = one_mood


def main(argv):
    if len(argv) != 3 or argv[0] not in MUTANTS:
        sys.stderr.write("usage: mutate.py <%s> <source> <destination>\n" % "|".join(sorted(MUTANTS)))
        return 2
    name, src, dst = argv
    with open(src, encoding="utf-8") as fh:
        body = fh.read()
    mutated = MUTANTS[name](body)
    if mutated == body:
        raise SystemExit("mutate: %s produced an identical file, nothing was broken" % name)
    with open(dst, "w", encoding="utf-8") as fh:
        fh.write(mutated)
    sys.stderr.write("mutate: wrote %s mutant to %s\n" % (name, dst))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
