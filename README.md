# repo-pet

A tiny creature that lives in your terminal status line and reacts to what your git
repository is actually doing.

**[Every mood, and the git state behind it →](https://jesserweigel.github.io/repo-pet/)**

> Measurements described here were taken on one development machine: an RTX 5090 with
> 32 GB of VRAM, 12 cores, 48 GB of RAM, running Linux under WSL2. Numbers from your own
> hardware will differ.

```
$ repo-pet
(·ω·) fed
```

It is a single Python file with no dependencies. It prints one short line, it never
writes to stderr on the normal path, it always exits 0, and it is built so that a
broken or hanging git cannot wedge your shell.

Catalog task `WEIRD-003`. Part of [722 things to build](https://github.com/JesseRWeigel/722-things-to-build).

## The point

A cute thing that reports the wrong repository state is worse than no cute thing, so
every mood comes from a rule you can look up. The rules are the table below, they are
evaluated top to bottom, and the first one that matches wins. `repo-pet --why` prints
the rule that fired, and `repo-pet --json` prints every signal it read.

## Mood table

Precedence runs down the table. Read it as: the creature is the first row whose rule is
true of your repository right now.

<!-- mood-table-start -->

| # | mood | face | ascii | rule |
|---|------|------|-------|------|
| 1 | `newborn` | `(·_·)` | `(._.)` | repository has no commits yet |
| 2 | `conflicted` | `(×_×)` | `(x_x)` | unmerged paths in the work tree |
| 3 | `tangled` | `(@_@)` | `(@_@)` | a rebase, merge, cherry-pick, revert, or bisect is in progress |
| 4 | `adrift` | `(°_°)` | `(o_O)` | detached HEAD |
| 5 | `dizzy` | `(*_*)` | `(*_*)` | this branch stopped being a descendant of the tip last seen, within 5 minutes |
| 6 | `sick` | `(·~·)` | `(.~.)` | uncommitted changes and no commit for 7 days |
| 7 | `buried` | `(>_<)` | `(>_<)` | 20 or more changed files |
| 8 | `glum` | `(T_T)` | `(T_T)` | recorded test result is a failure |
| 9 | `ecstatic` | `(^ω^)` | `(^o^)` | recorded test pass and a clean tree |
| 10 | `hoarding` | `(¬_¬)` | `(-_-;)` | 3 or more stash entries |
| 11 | `curious` | `(o_o)` | `(o_o)` | branch is behind its upstream |
| 12 | `anxious` | `(;_;)` | `(;_;)` | 5 or more unpushed commits |
| 13 | `nervous` | `(·_·;)` | `(._.;)` | uncommitted changes on the default branch |
| 14 | `eager` | `(^_^)` | `(^_^)` | 1 to 4 unpushed commits |
| 15 | `working` | `(·o·)` | `(.o.)` | uncommitted changes |
| 16 | `fed` | `(·ω·)` | `(.w.)` | clean tree, commit within the last hour |
| 17 | `sleepy` | `(-_-)` | `(-_-)` | clean tree, no commit for 3 days |
| 18 | `content` | `(·-·)` | `(.-.)` | clean tree, last commit between 1 hour and 3 days ago |

<!-- mood-table-end -->

Outside a git work tree the creature does not appear at all. `repo-pet` prints an empty
string and exits 0, so an unset segment in your prompt costs you nothing.

The table is not decoration. `test_repo_pet.py` builds a real temporary git repository
for every single row, puts it into that exact state, and asserts the creature. It also
asserts that this README's table matches the table in the source, so the two cannot
drift apart.

### How to read the moods

Two axes carry most of the meaning.

**Hunger tracks time since the last commit.** A clean tree that was committed within the
hour is `fed`. Between an hour and three days it is `content`. Past three days it goes
`sleepy`. If the tree is dirty and the last commit is more than a week old, the creature
is `sick`, because work is piling up outside history.

**Worry tracks unpushed commits.** One to four commits ahead of your upstream is `eager`.
Five or more is `anxious`. Being behind your upstream outranks both and shows `curious`,
because pulling comes before pushing.

Everything above those two axes is an interruption. A conflict, a half-finished rebase, a
detached HEAD, or a history rewrite in the last five minutes all outrank the ordinary
moods, because they are states you want to notice immediately.

### What counts as "dirty"

`dirty` is the total of staged files, unstaged modifications, untracked files, and
unmerged paths, as reported by `git status --porcelain=v2`. A file that is staged and
then edited again counts in both the staged and the unstaged column. `--json` breaks the
number down if you want to see the parts.

## Speed

It runs on every prompt, so the whole process has to be cheap. Measured on the development machine
(WSL2, 12 cores) by `scripts/verify.sh`, which fails the build if these numbers regress:

| case | median wall clock | slowest of the run |
|---|---|---|
| 200 file repo, cache disabled | **24.6 ms** | 32.3 ms |
| 200 file repo, cache hit | **14.9 ms** | 22.3 ms |
| 4000 file repo, cache disabled | **39.0 ms** | 49.7 ms |
| 4000 file repo, cache hit | **15.1 ms** | 37.2 ms |
| the git work alone, without interpreter startup | **2.6 ms** | |

The budget is 50 ms and `scripts/verify.sh` fails if the median goes over it. The 200
file numbers above are the ones it prints; you can see them in the pasted run under
Status. The huge-repo row comes from `python3 scripts/measure.py --files 4000`.

Roughly 12 ms of every figure above is the Python interpreter starting, which is the
floor for a script like this. That is why `subprocess`, `json`, and `hashlib` are
imported lazily, and why the stash depth, the default branch, and the in-progress
operation are read straight off the filesystem rather than by spawning more git.

The cold path spawns git twice: one `status --porcelain=v2 --branch` and one
`log -1 --format=%ct`. A third call, `merge-base --is-ancestor`, runs only in the moment
after the branch tip moves.

### Cache

Results are cached per repository for 2000 ms (`REPO_PET_TTL_MS`) under
`$XDG_CACHE_HOME/repo-pet`. The cache entry also carries the mtimes of `.git/index` and
`.git/HEAD`, so committing or staging something invalidates it immediately rather than
leaving a stale creature on screen for two seconds.

## It cannot hang your prompt

Every git subprocess draws from one shared wall-clock budget, 1200 ms by default
(`REPO_PET_TIMEOUT_MS`) for the entire run. Per-call timeouts alone would not be enough,
since three calls of one second each is still a three second stall in front of a prompt.
When the budget runs out, no further process is started, the creature does not appear,
and the exit code is 0.

There is a test for this. It puts a `git` on `PATH` that runs `sleep 30`, gives the pet a
300 ms budget, and asserts the whole command finishes in under three seconds with empty
output.

## Install

Copy the single file somewhere on your `PATH`:

```sh
git clone https://github.com/JesseRWeigel/repo-pet
install -m 0755 repo-pet/repo-pet ~/.local/bin/repo-pet
repo-pet --moods     # check it runs
```

It needs Python 3.8 or newer and `git`. Nothing else.

### bash

Add to `~/.bashrc`. `PROMPT_COMMAND` recomputes the creature before each prompt.

```bash
__repo_pet() { REPO_PET_PS1=$(repo-pet --face-only --color never); }
PROMPT_COMMAND="__repo_pet${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
PS1='\[\e[36m\]${REPO_PET_PS1}\[\e[0m\] \w \$ '
```

Use `--color never` here and let `PS1` supply the colour inside `\[ \]`. Bash decodes
`\[` and `\]` before it expands `${REPO_PET_PS1}`, so escape codes that arrive from
inside the variable are never marked as zero width, and readline then miscounts the
prompt and corrupts the line when you edit a long command. The cost is that the bash
prompt gets one fixed colour rather than the mood colour. Verified in a real bash:

```
REPO_PET_PS1=\(·ω·\)
expanded PS1=$'\E[36m(·ω·)\E[0m repo $ '
```

### zsh

Add to `~/.zshrc`. `setopt PROMPT_SUBST` is what makes the `$(...)` re-run each time.

```zsh
setopt PROMPT_SUBST
PROMPT='%F{242}$(repo-pet --face-only --color never)%f %~ %# '
```

Colouring through zsh's own `%F{}` keeps zsh in charge of measuring the prompt width, so
`--color never` is the safe form here for the same reason it is in bash.

This machine has no zsh installed, so this snippet is written from the documented
behaviour of `PROMPT_SUBST` and has not been run. The bash and tmux snippets above were
both executed. See Limitations.

### tmux

Add to `~/.tmux.conf`. The interval is in seconds, and 5 is plenty given the cache.

```tmux
set -g status-interval 5
set -g status-right '#(cd "#{pane_current_path}" && repo-pet --color never) | %H:%M '
```

`cd` into `pane_current_path` matters, because tmux runs status commands from the
server's working directory and not from the pane's. Verified on tmux 3.4 by attaching a
real client and reading the drawn status bar back off its screen, which produced:

```
(·ω·) fed | 21:10
```

### Starship

Add to `~/.config/starship.toml`:

```toml
[custom.repo_pet]
command = "repo-pet --color never"
when = true
format = "[$output]($style) "
style = "bold purple"
shell = ["sh", "-c"]
```

`when = true` is correct here because repo-pet already prints nothing outside a
repository, so letting it decide keeps the non-repo case at a single fast process.

This machine has no starship installed. The `command` above was run on its own and
produced `(·ω·) fed`, but the TOML block itself has not been loaded by starship. See
Limitations.

### Claude Code status line

repo-pet reads Claude Code's status-line JSON from stdin and uses
`workspace.current_dir`. In `~/.claude/settings.json`:

```json
{
  "statusLine": { "type": "command", "command": "repo-pet --color always" }
}
```

### Optional: react to your test suite

Two moods come from a marker file rather than from git. Write it from wherever your
tests run:

```sh
pytest && repo-pet tests pass || repo-pet tests fail
```

The marker lives at `.git/repo-pet-tests`, so it never dirties your work tree, and it
goes stale after 24 hours. `repo-pet tests clear` removes it. If you never call it,
`glum` and `ecstatic` simply never appear.

## Options

```
--dir PATH        inspect PATH instead of the current directory
--ascii           ASCII-only face (also REPO_PET_ASCII=1)
--unicode         force the Unicode face
--face-only       print the face without the mood word
--color MODE      always | never | auto (default auto: on when stdout is a tty)
--no-cache        skip the short-lived result cache
--why             print face, mood, and the rule that fired
--json            print every signal and the chosen mood as JSON
--bench [N]       time N runs of the full signal gathering
--moods           print the mood table
--version, --help
```

Unknown flags are ignored on purpose, so upgrading your shell config ahead of the script
cannot break your prompt.

### Environment

| variable | default | meaning |
|---|---|---|
| `REPO_PET_TIMEOUT_MS` | `1200` | total wall clock for all git calls in one run |
| `REPO_PET_TTL_MS` | `2000` | cache lifetime, `0` disables the cache |
| `REPO_PET_SICK_SECS` | `604800` | dirty-and-stale threshold for `sick` |
| `REPO_PET_SLEEPY_SECS` | `259200` | quiet threshold for `sleepy` |
| `REPO_PET_FED_SECS` | `3600` | recent-commit threshold for `fed` |
| `REPO_PET_BURIED_FILES` | `20` | changed files needed for `buried` |
| `REPO_PET_HOARD_STASH` | `3` | stash entries needed for `hoarding` |
| `REPO_PET_ANXIOUS_AHEAD` | `5` | unpushed commits needed for `anxious` |
| `REPO_PET_DIZZY_SECS` | `300` | how long a rewrite keeps the creature `dizzy` |
| `REPO_PET_TESTS_SECS` | `86400` | how long a recorded test result stays fresh |
| `REPO_PET_HOME` | `$XDG_CACHE_HOME/repo-pet` | where the cache and per-repo state live |
| `REPO_PET_ASCII` | unset | force ASCII faces |
| `REPO_PET_COLOR` | unset | force colour even when stdout is not a tty |
| `NO_COLOR` | unset | disable colour, honoured ahead of everything else |
| `GIT_CEILING_DIRECTORIES` | unset | stop the upward repository search, same meaning as in git |

## Docs page

`docs/index.html` is a self-contained page showing every mood next to the git state that
produces it, with a toggle that lets you set a repository state and watch the creature
change. It has no external assets and works offline. It is generated by hand and checked
against the source's mood table by the test suite.

## Verify

```sh
bash scripts/verify.sh
```

The script runs the full test suite, measures the runtime and fails if the median
exceeds its stated budget, checks the docs page for the things a browser check cannot
see cheaply, and greps every tracked file for home directory paths.

## Status

Pasted from a real run of `bash scripts/verify.sh`, exit code 0, on 2026-07-26.
The port number and the temp directory names differ from run to run.

```
== environment
Python 3.12.3
git version 2.43.0
repo-pet 1.0.0

== test suite
Checking out a sibling branch moves HEAD sideways without rewriting anything. ... ok
test_a_recorded_pass_does_not_survive_the_tree_going_dirty (test_repo_pet.TestResultMarker.test_a_recorded_pass_does_not_survive_the_tree_going_dirty) ... ok
test_bad_usage_exits_nonzero_without_touching_the_repo (test_repo_pet.TestResultMarker.test_bad_usage_exits_nonzero_without_touching_the_repo) ... ok
test_clear_removes_marker (test_repo_pet.TestResultMarker.test_clear_removes_marker) ... ok
test_marker_expires (test_repo_pet.TestResultMarker.test_marker_expires) ... ok
test_marker_lives_inside_git_dir (test_repo_pet.TestResultMarker.test_marker_lives_inside_git_dir) ... ok
test_record_pass_then_fail (test_repo_pet.TestResultMarker.test_record_pass_then_fail) ... ok

----------------------------------------------------------------------
Ran 70 tests in 8.330s

OK

== runtime budget
  repository: 200 tracked files, 25 runs each
  cold, cache disabled   median   24.6 ms   min   21.4   max   32.3
  warm, cache hit        median   14.9 ms   min   13.9   max   22.3
  budget 50 ms, worst median 24.6 ms

== the tests can fail
mutate: wrote always-clean mutant to /tmp/repo-pet-verify-Z1l0zn/always-clean
  always-clean   mutant: suite exits 1, Ran 70 tests FAILED (failures=10) 
mutate: wrote one-mood mutant to /tmp/repo-pet-verify-Z1l0zn/one-mood
  one-mood       mutant: suite exits 1, Ran 70 tests FAILED (failures=22) 

== docs page in a real browser
v24.13.0
  playwright-core from ../a11y-sweep/node_modules
  chromium: Google Chrome for Testing 145.0.7632.6 
  served docs/ on port 43127
  ok    server returns our page, not someone else's
  ok    ladder rendered all 18 moods
  ok    every ladder row has a face, an ascii face, a rule, and a status word
  ok    exactly one row is marked as the winner
  ok    status is carried by a word, not by colour alone
  ok    static reference table has 18 rows
  ok    data-theme="light" overrides a dark OS preference
  ok    data-theme="dark" still resolves dark
  ok    preset "fresh" shows fed
  ok    preset "fresh" highlights the fed row
  ok    preset "midedit" shows working
  ok    preset "midedit" highlights the working row
  ok    preset "rebase" shows tangled
  ok    preset "rebase" highlights the tangled row
  ok    preset "conflict" shows conflicted
  ok    preset "conflict" highlights the conflicted row
  ok    preset "hoard" shows hoarding
  ok    preset "hoard" highlights the hoarding row
  ok    preset "unpushed" shows anxious
  ok    preset "unpushed" highlights the anxious row
  ok    preset "newborn" shows newborn
  ok    preset "newborn" highlights the newborn row
  ok    a stepper changes both the readout and the creature
  ok    the theme button flips the page
  ok    collected 618 page verdicts for the cross-check
  ok    the sampled states reach a wide spread of moods
  ok    no horizontal document scroll at 390px
  ok    no horizontal body scroll at 390px
  ok    nothing pokes out past the viewport at 390px
  ok    data-theme="dark" overrides a light OS preference
  ok    body text clears 4.5:1 against the ground in the dark theme
  ok    body text clears 4.5:1 against the ground in the light theme
  ok    presets work at 390px
  ok    the page loaded no external resources
  ok    no uncaught JavaScript errors
  ok    no console errors

browser check passed, 36 assertions

== the page agrees with the tool
crosschecked 618 states from the browser against the Python classifier
moods seen: adrift=34, anxious=26, buried=115, conflicted=51, content=1, curious=46, dizzy=35, eager=18, ecstatic=1, fed=4, glum=16, hoarding=54, nervous=19, newborn=42, sick=84, sleepy=5, tangled=36, working=31
the page and the tool agree on every state

== nothing private or unportable is committed
  no /home/<user>/ or /Users/<user>/ paths in tracked files
  no credential shaped strings in tracked files
  every source file is tracked

VERIFY OK
```

## Limitations

- **Two of the four install recipes are untested.** The bash snippet was run in a real
  bash and its expanded `PS1` inspected, and the tmux snippet was run on tmux 3.4 with a
  real client attached and the drawn status bar read back. Neither zsh nor starship is
  installed on the development machine, so those two blocks are written from the
  documented behaviour and have not been executed. The `repo-pet` command inside each
  was run on its own and works.
- **Speed numbers are from one machine.** WSL2 on a 12 core desktop with a warm page
  cache. A cold filesystem, a network mount, or a spinning disk will be slower. The
  budget asserted in the tests is a median, not a worst case, and the slowest of 21 runs
  is routinely two to three times the median because of process scheduling.
- **`sick`, `sleepy`, `content`, and `fed` read the commit date, not the author date.**
  Rebasing an old branch makes it look freshly fed even though the work is old.
- **`dizzy` needs to have seen the repository before.** It compares the current tip
  against the tip recorded in `$REPO_PET_HOME` on a previous run. On a repository the
  pet has never visited, the first rewrite after the first visit is the earliest one it
  can notice. It is also keyed by branch name, so rewriting a branch, switching away, and
  switching back inside the five minute window still reads as `dizzy`.
- **`curious` only knows what you have fetched.** repo-pet never touches the network, so
  "behind" means behind the remote-tracking ref on disk. Without a fetch it will not know
  the upstream moved. This is deliberate: a prompt command must not do network I/O.
- **The default branch is guessed when there is no `origin/HEAD`.** It falls back to the
  names `main`, `master`, `trunk`, and `default`. A repository whose trunk is called
  something else and which has no `origin/HEAD` will never show `nervous`.
- **Submodules are not inspected.** The pet describes the work tree it is standing in.
- **`buried` counts files, not lines.** One enormous diff in a single file reads as
  `working`.
- **`tangled` covers five different operations with one face.** `--json` names which one
  in the `in_progress` field, but the status line does not distinguish them.
- **Faces assume a font with the Latin-1 and Greek characters used.** They are all single
  width and the test suite asserts that, but if your terminal disagrees, `--ascii` gives
  you pure ASCII.
- **The cache can show a two second stale mood** for changes that touch neither
  `.git/index` nor `.git/HEAD`, which mostly means editing a file in your editor. Set
  `REPO_PET_TTL_MS=0` if you want it always live, at the cost of spawning git on every
  prompt.
- **Not tested on Windows outside WSL2, or on macOS.** There is nothing platform-specific
  in it beyond POSIX process handling, but that is an untested claim rather than a
  measured one.

## License

MIT.
