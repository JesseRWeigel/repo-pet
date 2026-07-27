#!/usr/bin/env bash
# Verify repo-pet. Exits 0 only when every section below actually ran and actually passed.
#
# Rules this script follows, taken from the fleet's operating notes:
#
#   A skipped section is "could not verify", never "verified". Every precondition exits
#   nonzero rather than warning and carrying on, because a suite that silently drops the
#   browser section would pass on a syntax error in the page.
#
#   A verify command that passes on a broken implementation is worthless. Section 4
#   breaks the state reader and then the classifier and requires the suite to fail on
#   both. If either mutant passes, this script fails.
#
#   Where a number matters, measure it. Section 3 times the real process from outside
#   and prints what it saw.

set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$PWD"

step() { printf '\n== %s\n' "$1"; }
die() { printf 'VERIFY FAILED: %s\n' "$1" >&2; exit 1; }

WORK="$(mktemp -d -t repo-pet-verify-XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

# ---------------------------------------------------------------------------
step "environment"
# ---------------------------------------------------------------------------
command -v python3 >/dev/null 2>&1 || die "python3 is not on PATH"
command -v git >/dev/null 2>&1 || die "git is not on PATH"
python3 --version
git --version

PY_OK="$(python3 -c 'import sys; print(1 if sys.version_info >= (3, 8) else 0)')"
[ "$PY_OK" = "1" ] || die "python 3.8 or newer is required, found $(python3 --version)"

[ -f "$ROOT/repo-pet" ] || die "repo-pet is missing"
[ -x "$ROOT/repo-pet" ] || die "repo-pet is not executable"
python3 -c "import ast,sys; ast.parse(open(sys.argv[1], encoding='utf-8').read())" "$ROOT/repo-pet" \
  || die "repo-pet does not parse"
printf 'repo-pet %s\n' "$(python3 "$ROOT/repo-pet" --version | awk '{print $2}')"

# ---------------------------------------------------------------------------
step "test suite"
# ---------------------------------------------------------------------------
# Real temporary git repositories, one per mood, plus the negative controls.
# Written to a log first rather than piped into tail: under `set -e -o pipefail` a
# failing pipeline kills this script at the pipe, before the status can be read and
# before die() can say what went wrong. The exit code was right and the message was
# missing, which is the worst way for a verify script to fail.
set +e
python3 -m unittest discover -s "$ROOT" -p 'test_*.py' -v >"$WORK/tests.log" 2>&1
TEST_STATUS=$?
set -e
tail -12 "$WORK/tests.log"
if [ "$TEST_STATUS" -ne 0 ]; then
  printf '\nfailing tests:\n' >&2
  grep -E '^(FAIL|ERROR):' "$WORK/tests.log" >&2 || true
  die "the test suite failed (exit $TEST_STATUS)"
fi

# ---------------------------------------------------------------------------
step "runtime budget"
# ---------------------------------------------------------------------------
BUDGET_MS=50
python3 "$ROOT/scripts/measure.py" --files 200 --runs 25 --budget-ms "$BUDGET_MS" \
  || die "repo-pet is slower than the ${BUDGET_MS} ms budget"

# ---------------------------------------------------------------------------
step "the tests can fail"
# ---------------------------------------------------------------------------
# Break the tool on purpose, twice, and require the suite to notice each time.
for MUTANT in always-clean one-mood; do
  MUT="$WORK/$MUTANT"
  python3 "$ROOT/scripts/mutate.py" "$MUTANT" "$ROOT/repo-pet" "$MUT"
  chmod +x "$MUT"
  set +e
  REPO_PET_BIN="$MUT" python3 -m unittest discover -s "$ROOT" -p 'test_*.py' >"$WORK/$MUTANT.log" 2>&1
  MUTANT_STATUS=$?
  set -e
  if [ "$MUTANT_STATUS" -eq 0 ]; then
    printf 'the "%s" mutant passed the suite, so the suite proves nothing\n' "$MUTANT" >&2
    tail -20 "$WORK/$MUTANT.log" >&2
    die "mutation testing found the suite cannot fail"
  fi
  MUTANT_SUMMARY="$(grep -oE '(FAILED \(.*\)|Ran [0-9]+ tests)' "$WORK/$MUTANT.log" | tr '\n' ' ' || true)"
  printf '  %-14s mutant: suite exits %d, %s\n' "$MUTANT" "$MUTANT_STATUS" "$MUTANT_SUMMARY"
done

# ---------------------------------------------------------------------------
step "docs page in a real browser"
# ---------------------------------------------------------------------------
[ -f "$ROOT/docs/index.html" ] || die "docs/index.html is missing"
command -v node >/dev/null 2>&1 || die "node is not on PATH, cannot check the docs page"
node --version
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
[ "$NODE_MAJOR" -ge 18 ] || die "node 18 or newer is required, found $(node --version)"

# repo-pet ships no dependencies, so playwright-core is borrowed. Look in the usual
# places, then give up loudly rather than skipping the browser section.
if [ -z "${REPO_PET_NODE_MODULES:-}" ]; then
  for CANDIDATE in "$ROOT" "$ROOT/.." "$ROOT/../a11y-sweep"; do
    if [ -d "$CANDIDATE/node_modules/playwright-core" ]; then
      REPO_PET_NODE_MODULES="$(cd "$CANDIDATE" && pwd)"
      break
    fi
  done
fi
[ -n "${REPO_PET_NODE_MODULES:-}" ] \
  || die "playwright-core not found; set REPO_PET_NODE_MODULES to a directory containing node_modules/playwright-core"
export REPO_PET_NODE_MODULES
# Printed relative to the project root. This line ends up pasted into the README's
# Status section, and an absolute path there would be both private and unportable.
printf '  playwright-core from %s\n' \
  "$(python3 -c 'import os,sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' \
      "$REPO_PET_NODE_MODULES/node_modules" "$ROOT")"

BROWSER="$(node -e 'const{chromium}=require("playwright-core");process.stdout.write(chromium.executablePath())' \
  --input-type=commonjs 2>/dev/null || true)"
if [ -z "$BROWSER" ]; then
  BROWSER="$(cd "$REPO_PET_NODE_MODULES" && node -e 'const{chromium}=require("playwright-core");process.stdout.write(chromium.executablePath())')"
fi
[ -x "$BROWSER" ] || die "chromium is missing at ${BROWSER:-<unresolved>}; run: npx playwright install chromium"
printf '  chromium: %s\n' "$("$BROWSER" --version)"

VERDICTS="$WORK/verdicts.json"
node "$ROOT/scripts/check_page.mjs" "$VERDICTS" || die "the docs page failed its browser check"
[ -s "$VERDICTS" ] || die "the browser check produced no verdicts to cross-check"

# ---------------------------------------------------------------------------
step "the page agrees with the tool"
# ---------------------------------------------------------------------------
# The page reimplements the mood ladder in JavaScript. Recompute every verdict the
# browser produced using the shipping Python code, so the two cannot drift apart.
python3 "$ROOT/scripts/crosscheck_page.py" "$VERDICTS" \
  || die "the docs page and the tool disagree about at least one repository state"

# ---------------------------------------------------------------------------
step "nothing private or unportable is committed"
# ---------------------------------------------------------------------------
# Written independently of the equivalent test, on purpose: a check that shares its
# regex with the thing it checks inherits that regex's blind spots.
cd "$ROOT"
if git grep -nE '/(home|Users)/[A-Za-z0-9._-]+/' -- . >"$WORK/homepaths" 2>/dev/null; then
  cat "$WORK/homepaths" >&2
  die "a home directory path is committed"
fi
printf '  no /home/<user>/ or /Users/<user>/ paths in tracked files\n'

# Case sensitive on purpose. AWS key ids are uppercase by definition, and a
# case-insensitive sweep false-positives on ordinary base64.
if git grep -nE '(AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{32,}|ghp_[A-Za-z0-9]{36}|-----BEGIN [A-Z ]*PRIVATE KEY-----)' -- . >"$WORK/secrets" 2>/dev/null; then
  cat "$WORK/secrets" >&2
  die "something credential shaped is committed"
fi
printf '  no credential shaped strings in tracked files\n'

UNTRACKED_PY="$(git status --porcelain -- '*.py' 'repo-pet' 'scripts' 'docs' | grep '^??' || true)"
if [ -n "$UNTRACKED_PY" ]; then
  printf '%s\n' "$UNTRACKED_PY" >&2
  die "source files are not committed"
fi
printf '  every source file is tracked\n'

printf '\nVERIFY OK\n'
