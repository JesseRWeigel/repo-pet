# repo-pet

A tiny creature that lives in your terminal status line and reacts to what your git
repository is actually doing.

```
$ repo-pet
(·ω·) fed
```

It is a single Python file with no dependencies. It prints one short line, it never
writes to stderr on the normal path, it always exits 0, and it is built so that a
broken or hanging git cannot wedge your shell.

Catalog task `WEIRD-003`. Part of [thousand](https://github.com/JesseRWeigel/722-things-to-build).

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

It runs on every prompt, so the whole process has to be cheap. Measured on this machine
(WSL2, 12 cores) by `scripts/verify.sh`, which fails the build if these numbers regress:

| case | median wall clock |
|---|---|
| 200 file repo, no cache | **17.9 ms** |
| 200 file repo, cache hit | **13.9 ms** |
| 4000 file repo, no cache | **35.3 ms** |
| 4000 file repo, cache hit | **13.8 ms** |
| the git work alone, no interpreter startup | **3.9 ms** |

The budget asserted in the tests is 50 ms median for every cached case and for the
normal-repo cold case. Most of the remaining time is the Python interpreter starting up,
which is why `subprocess`, `json`, and `hashlib` are imported lazily and why the stash
depth, the default branch, and the in-progress operation are read straight off the
filesystem instead of by spawning more git.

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
__repo_pet() { REPO_PET_PS1=$(repo-pet --face-only --color always); }
PROMPT_COMMAND="__repo_pet${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
PS1='\[\e[2m\]${REPO_PET_PS1}\[\e[0m\] \w \$ '
```

Assigning to a variable in `PROMPT_COMMAND` and expanding it in `PS1` keeps the escape
sequences out of bash's line-length accounting.

### zsh

Add to `~/.zshrc`. `setopt PROMPT_SUBST` is what makes the `$(...)` re-run each time.

```zsh
setopt PROMPT_SUBST
PROMPT='%F{242}$(repo-pet --face-only --color never)%f %~ %# '
```

Colouring through zsh's own `%F{}` is better than letting the pet emit ANSI codes,
because zsh then measures the prompt width correctly. Use `--color never` for that, or
`--color always` if you would rather have the mood colours.

### tmux

Add to `~/.tmux.conf`. The interval is in seconds, and 5 is plenty given the cache.

```tmux
set -g status-interval 5
set -g status-right '#(cd "#{pane_current_path}" && repo-pet --color never) | %H:%M '
```

`cd` into `pane_current_path` matters, because tmux runs status commands from the
server's working directory and not from the pane's.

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

Starship already knows when you are in a repository, but `when = true` is correct here
because repo-pet prints nothing outside one anyway, and letting it decide keeps the
non-repo case at a single fast process.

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

Pasted from a real run of `bash scripts/verify.sh` on 2026-07-26.

```
VERIFY-OUTPUT-PLACEHOLDER
```

## Limitations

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
