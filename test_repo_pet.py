#!/usr/bin/env python3
"""Tests for repo-pet.

Everything here builds real temporary git repositories with `git init` and runs the
real CLI as a subprocess. Nothing is mocked, because the whole point of the tool is
that its mood comes from actual repository state, and a mock would let a broken reader
pass.

Set REPO_PET_BIN to test a different copy of the script. verify.sh uses that to point
the mood tests at deliberately broken mutants and check that they fail.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("REPO_PET_BIN") or os.path.join(HERE, "repo-pet")
README = os.path.join(HERE, "README.md")
BUDGET_MS = 50.0

# The script has no .py suffix, so importlib needs to be told which loader to use.
_loader = SourceFileLoader("repo_pet_mod", BIN)
_spec = importlib.util.spec_from_loader("repo_pet_mod", _loader)
petmod = importlib.util.module_from_spec(_spec)
_loader.exec_module(petmod)


def base_env(home, ceiling):
    env = dict(os.environ)
    env.update(
        {
            "HOME": home,
            "GIT_CONFIG_GLOBAL": os.path.join(home, "gitconfig-absent"),
            "GIT_CONFIG_SYSTEM": os.path.join(home, "gitconfig-absent"),
            "GIT_AUTHOR_NAME": "Pet Test",
            "GIT_AUTHOR_EMAIL": "pet@example.com",
            "GIT_COMMITTER_NAME": "Pet Test",
            "GIT_COMMITTER_EMAIL": "pet@example.com",
            "GIT_TERMINAL_PROMPT": "0",
            # Nothing above the sandbox may be discovered as a repository, by the pet
            # or by git. Shared machines grow stray .git directories in /tmp, and a
            # test that quietly picked one up would be measuring the wrong repo.
            "GIT_CEILING_DIRECTORIES": ceiling,
            "REPO_PET_HOME": os.path.join(home, "petstate"),
            "REPO_PET_TTL_MS": "0",
            "NO_COLOR": "1",
        }
    )
    for stale in ("XDG_CACHE_HOME", "REPO_PET_ASCII", "REPO_PET_COLOR", "REPO_PET_DEBUG"):
        env.pop(stale, None)
    return env


class Sandbox:
    """A temp directory plus git helpers, with git identity and config isolated."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="repo-pet-test-")
        self.home = os.path.join(self.root, "home")
        os.makedirs(self.home)
        self.env = base_env(self.home, self.root)

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def git(self, cwd, *args, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        proc = subprocess.run(
            ["git"] + list(args),
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
        )
        if kw.get("check", True) and proc.returncode != 0:
            raise AssertionError(
                "git %s failed in %s: %s" % (" ".join(args), cwd, proc.stderr.decode())
            )
        return proc

    def new_repo(self, name, branch="feature"):
        d = self.path(name)
        os.makedirs(d, exist_ok=True)
        self.git(d, "init", "-q")
        self.git(d, "symbolic-ref", "HEAD", "refs/heads/" + branch)
        return d

    def write(self, repo, name, text):
        p = os.path.join(repo, name)
        parent = os.path.dirname(p)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def commit(self, repo, message, ago_secs=0):
        stamp = "@%d +0000" % int(time.time() - ago_secs)
        self.git(repo, "add", "-A")
        self.git(
            repo,
            "commit",
            "-q",
            "-m",
            message,
            env={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
        )

    def pet(self, *args, **kw):
        cwd = kw.pop("cwd", self.root)
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        stdin = kw.pop("stdin", None)
        proc = subprocess.run(
            [sys.executable, BIN] + list(args),
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            input=stdin if stdin is not None else b"",
        )
        return proc

    def signals(self, repo, *extra, **kw):
        import json

        proc = self.pet("--json", "--dir", repo, *extra, **kw)
        if proc.returncode != 0:
            raise AssertionError(
                "repo-pet exited %d: %s" % (proc.returncode, proc.stderr.decode())
            )
        out = proc.stdout.decode().strip()
        if not out:
            raise AssertionError(
                "repo-pet printed nothing for %s (stderr: %s)" % (repo, proc.stderr.decode())
            )
        return json.loads(out)

    def mood(self, repo, *extra, **kw):
        return self.signals(repo, *extra, **kw)["mood"]


class SandboxCase(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.close)


def upstream_clone(sb, name, extra_local_commits=0, fetch_remote_commit=False):
    """A clone of a bare upstream, optionally ahead of it or knowingly behind it."""
    up = sb.path(name + ".git")
    os.makedirs(up)
    sb.git(up, "init", "-q", "--bare")
    sb.git(up, "symbolic-ref", "HEAD", "refs/heads/main")
    seed = sb.path(name + "-seed")
    sb.git(sb.root, "clone", "-q", up, seed)
    sb.git(seed, "symbolic-ref", "HEAD", "refs/heads/main")
    sb.write(seed, "f.txt", "a\n")
    sb.commit(seed, "a")
    sb.git(seed, "push", "-q", "-u", "origin", "main")
    clone = sb.path(name)
    sb.git(sb.root, "clone", "-q", up, clone)
    if fetch_remote_commit:
        sb.write(seed, "f.txt", "b\n")
        sb.commit(seed, "b")
        sb.git(seed, "push", "-q", "origin", "main")
        sb.git(clone, "fetch", "-q", "origin")
    for i in range(extra_local_commits):
        sb.write(clone, "local%02d.txt" % i, "local only\n")
        sb.commit(clone, "local %d" % i)
    return clone


# ---------------------------------------------------------------------------
# Every documented mood must be reachable from a real repository state.
# ---------------------------------------------------------------------------

class MoodReachability(SandboxCase):
    """One builder per mood. build_all() is also the negative control's data source."""

    def build_newborn(self):
        return self.sb.new_repo("newborn")

    def build_conflicted(self):
        r = self.sb.new_repo("conflicted", branch="main")
        self.sb.write(r, "f.txt", "base\n")
        self.sb.commit(r, "base")
        self.sb.git(r, "checkout", "-q", "-b", "side")
        self.sb.write(r, "f.txt", "side\n")
        self.sb.commit(r, "side")
        self.sb.git(r, "checkout", "-q", "main")
        self.sb.write(r, "f.txt", "mine\n")
        self.sb.commit(r, "mine")
        merge = self.sb.git(r, "merge", "side", check=False)
        self.assertNotEqual(0, merge.returncode, "the merge was supposed to conflict")
        return r

    def build_tangled(self):
        """A rebase stopped part way through, with no conflict in the work tree."""
        r = self.sb.new_repo("tangled", branch="feature")
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.sb.write(r, "g.txt", "two\n")
        self.sb.commit(r, "two")
        # --exec false makes the rebase halt after replaying the commit cleanly.
        self.sb.git(r, "rebase", "-q", "--exec", "false", "HEAD~1", check=False)
        self.assertTrue(
            os.path.isdir(os.path.join(r, ".git", "rebase-merge")),
            "the rebase was supposed to stop and leave state behind",
        )
        return r

    def build_adrift(self):
        r = self.sb.new_repo("adrift", branch="main")
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.sb.write(r, "f.txt", "two\n")
        self.sb.commit(r, "two")
        self.sb.git(r, "checkout", "-q", "HEAD~1")
        return r

    def build_dizzy(self):
        r = self.sb.new_repo("dizzy")
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.sb.write(r, "f.txt", "two\n")
        self.sb.commit(r, "two")
        # The pet has to see the pre-rewrite tip before it can notice the rewrite.
        first = self.sb.mood(r)
        self.assertNotEqual("dizzy", first, "dizzy must require a rewrite, not a first look")
        self.sb.git(r, "reset", "--hard", "-q", "HEAD~1")
        return r

    def build_sick(self):
        r = self.sb.new_repo("sick")
        self.sb.write(r, "f.txt", "old\n")
        self.sb.commit(r, "old", ago_secs=30 * 86400)
        self.sb.write(r, "f.txt", "edited but never committed\n")
        return r

    def build_buried(self):
        r = self.sb.new_repo("buried")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        for i in range(25):
            self.sb.write(r, "new%02d.txt" % i, "x\n")
        return r

    def build_glum(self):
        r = self.sb.new_repo("glum")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.sb.pet("tests", "fail", "--dir", r)
        return r

    def build_ecstatic(self):
        r = self.sb.new_repo("ecstatic")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.sb.pet("tests", "pass", "--dir", r)
        return r

    def build_hoarding(self):
        r = self.sb.new_repo("hoarding")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        for i in range(3):
            self.sb.write(r, "f.txt", "change %d\n" % i)
            self.sb.git(r, "stash", "push", "-q", "-m", "s%d" % i)
        return r

    def build_curious(self):
        return upstream_clone(self.sb, "curious", fetch_remote_commit=True)

    def build_anxious(self):
        return upstream_clone(self.sb, "anxious", extra_local_commits=5)

    def build_eager(self):
        return upstream_clone(self.sb, "eager", extra_local_commits=1)

    def build_nervous(self):
        r = self.sb.new_repo("nervous", branch="main")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.sb.write(r, "f.txt", "uncommitted\n")
        return r

    def build_working(self):
        r = self.sb.new_repo("working", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.sb.write(r, "f.txt", "uncommitted\n")
        return r

    def build_fed(self):
        r = self.sb.new_repo("fed")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "just now")
        return r

    def build_sleepy(self):
        r = self.sb.new_repo("sleepy")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "old", ago_secs=5 * 86400)
        return r

    def build_content(self):
        r = self.sb.new_repo("content")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "earlier today", ago_secs=2 * 3600)
        return r

    def build_all(self):
        """Return {intended_mood: observed_mood} for every documented mood."""
        observed = {}
        for name, _, _, _, _ in petmod.MOODS:
            builder = getattr(self, "build_" + name, None)
            self.assertIsNotNone(builder, "no builder for documented mood %r" % name)
            observed[name] = self.sb.mood(builder())
        return observed

    def test_every_documented_mood_is_reachable(self):
        observed = self.build_all()
        wrong = {k: v for k, v in observed.items() if k != v}
        self.assertEqual({}, wrong, "constructed states produced the wrong mood")

    def test_negative_control_every_mood_is_distinct(self):
        """A classifier that ignored repo state could not produce this many moods."""
        observed = self.build_all()
        distinct = set(observed.values())
        self.assertEqual(
            len(petmod.MOODS),
            len(distinct),
            "expected one distinct mood per documented mood, got %s" % sorted(distinct),
        )


# ---------------------------------------------------------------------------
# The three negative controls the brief calls for, each on its own.
# ---------------------------------------------------------------------------

class NegativeControls(SandboxCase):
    DIRTY_MOODS = {"working", "nervous", "sick", "buried", "conflicted"}
    CLEAN_MOODS = {"fed", "content", "sleepy", "ecstatic"}

    def test_a_clean_repo_never_shows_a_dirty_mood(self):
        r = self.sb.new_repo("clean", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        sig = self.sb.signals(r)
        self.assertEqual(0, sig["dirty"], sig)
        self.assertNotIn(sig["mood"], self.DIRTY_MOODS, sig)
        self.assertIn(sig["mood"], self.CLEAN_MOODS, sig)

    def test_b_a_dirty_repo_never_shows_a_clean_mood(self):
        r = self.sb.new_repo("dirty", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.sb.write(r, "f.txt", "edited\n")
        sig = self.sb.signals(r)
        self.assertEqual(1, sig["dirty"], sig)
        self.assertNotIn(sig["mood"], self.CLEAN_MOODS, sig)
        self.assertIn(sig["mood"], self.DIRTY_MOODS, sig)

    def test_b2_one_repo_two_states_two_moods(self):
        """The cheapest control there is: same directory, one file changed."""
        r = self.sb.new_repo("pair", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        clean = self.sb.mood(r)
        self.sb.write(r, "f.txt", "now dirty\n")
        dirty = self.sb.mood(r)
        self.assertNotEqual(clean, dirty, "clean and dirty trees produced the same mood")
        self.assertEqual(("fed", "working"), (clean, dirty))

    def test_c_non_repo_gives_the_documented_output_not_a_false_clean(self):
        """A plain directory must be silent, and a repo beside it must not be.

        The positive half matters as much as the negative half. Silence alone could
        mean the pet is broken everywhere, so the same invocation, same environment,
        one directory over, has to produce a creature.
        """
        plain = self.sb.path("plain-dir")
        os.makedirs(plain)

        for label, args in (("cwd", ()), ("--dir", ("--dir", plain))):
            proc = self.sb.pet(*args, cwd=plain if not args else self.sb.root)
            self.assertEqual(0, proc.returncode, "%s exited %d" % (label, proc.returncode))
            self.assertEqual(b"", proc.stdout, "%s printed %r" % (label, proc.stdout))

        why = self.sb.pet("--why", "--dir", plain)
        self.assertEqual(0, why.returncode)
        self.assertEqual(petmod.NO_REPO_WHY + "\n", why.stdout.decode())
        self.assertNotIn(b"clean", why.stdout)

        # Positive half: discovery is working in this sandbox.
        r = self.sb.new_repo("beside", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.assertEqual("fed", self.sb.mood(r))

    def test_c2_an_empty_dot_git_directory_is_not_a_repository(self):
        """A stray empty `.git` really exists in the wild, for instance at /tmp."""
        fake = self.sb.path("fake")
        os.makedirs(os.path.join(fake, ".git"))
        self.assertIsNone(petmod.discover(fake))
        proc = self.sb.pet("--why", "--dir", fake)
        self.assertEqual(petmod.NO_REPO_WHY + "\n", proc.stdout.decode())

    def test_c3_a_repo_below_a_broken_dot_git_is_still_found(self):
        """Rejecting an invalid .git must not stop the walk from finding a real one."""
        outer = self.sb.path("outer")
        os.makedirs(os.path.join(outer, ".git"))
        inner = os.path.join(outer, "inner")
        os.makedirs(inner)
        self.sb.git(inner, "init", "-q")
        self.sb.write(inner, "f.txt", "x\n")
        self.sb.commit(inner, "start")
        deep = os.path.join(inner, "a", "b")
        os.makedirs(deep)
        found = petmod.discover(deep)
        self.assertIsNotNone(found)
        self.assertEqual(inner, found[0])


# ---------------------------------------------------------------------------
# It must never block a prompt.
# ---------------------------------------------------------------------------

class NeverBlocks(SandboxCase):
    def fake_git(self, body):
        """Put a fake `git` first on PATH and return the PATH to use."""
        d = self.sb.path("fakebin-%d" % len(os.listdir(self.sb.root)))
        os.makedirs(d, exist_ok=True)
        script = os.path.join(d, "git")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n" + body)
        os.chmod(script, 0o755)
        return d + os.pathsep + os.environ.get("PATH", "")

    def working_repo(self, name="slow"):
        r = self.sb.new_repo(name, branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        return r

    def test_a_git_that_never_returns_cannot_block_the_prompt(self):
        r = self.working_repo()
        self.assertEqual("fed", self.sb.mood(r), "sanity: real git works here")
        path = self.fake_git("sleep 30\n")
        start = time.perf_counter()
        proc = self.sb.pet("--dir", r, env={"PATH": path, "REPO_PET_TIMEOUT_MS": "300"})
        elapsed = time.perf_counter() - start
        self.assertEqual(0, proc.returncode)
        self.assertEqual(b"", proc.stdout, "a hung git must produce no creature")
        self.assertLess(elapsed, 3.0, "took %.2fs against a 300 ms budget" % elapsed)

    def test_the_timeout_reason_is_reported_honestly(self):
        r = self.working_repo("slowwhy")
        path = self.fake_git("sleep 30\n")
        proc = self.sb.pet("--why", "--dir", r, env={"PATH": path, "REPO_PET_TIMEOUT_MS": "300"})
        self.assertEqual(petmod.FAILURES["timeout"] + "\n", proc.stdout.decode())

    def test_the_budget_is_shared_across_calls_not_per_call(self):
        """Three calls of one second each must not add up to three seconds."""
        r = self.working_repo("budget")
        path = self.fake_git("sleep 30\n")
        env = dict(self.sb.env)
        env["PATH"] = path
        old = os.environ.get("PATH")
        os.environ["PATH"] = path
        try:
            budget = petmod.Budget(0.25)
            start = time.perf_counter()
            first = petmod.git(r, ["status"], budget)
            second = petmod.git(r, ["log"], budget)
            elapsed = time.perf_counter() - start
        finally:
            if old is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = old
        self.assertEqual("timeout", first[2])
        self.assertEqual("timeout", second[2])
        self.assertTrue(budget.exhausted)
        self.assertLess(elapsed, 1.0, "two calls took %.2fs on a 250 ms budget" % elapsed)

    def test_git_unavailable_is_silent_and_says_so(self):
        r = self.working_repo("nogit")
        empty_bin = self.sb.path("empty-bin")
        os.makedirs(empty_bin, exist_ok=True)
        self.assertEqual("fed", self.sb.mood(r))  # works when git is present
        proc = self.sb.pet("--dir", r, env={"PATH": empty_bin})
        self.assertEqual(0, proc.returncode)
        self.assertEqual(b"", proc.stdout)
        why = self.sb.pet("--why", "--dir", r, env={"PATH": empty_bin})
        self.assertEqual(petmod.FAILURES["unavailable"] + "\n", why.stdout.decode())

    def test_git_that_refuses_is_reported_as_refusal_not_as_a_timeout(self):
        r = self.working_repo("refuse")
        path = self.fake_git("exit 128\n")
        why = self.sb.pet("--why", "--dir", r, env={"PATH": path})
        self.assertEqual(petmod.FAILURES["refused"] + "\n", why.stdout.decode())

    def test_stdin_that_never_closes_cannot_block(self):
        """An inherited pipe with no data must not make the pet wait for it."""
        r = self.working_repo("pipe")
        start = time.perf_counter()
        proc = subprocess.Popen(
            [sys.executable, BIN, "--ascii"],
            cwd=r,
            env=self.sb.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out, _ = proc.communicate(timeout=10)
        elapsed = time.perf_counter() - start
        self.assertEqual(0, proc.returncode)
        self.assertEqual(b"(.w.) fed\n", out)
        self.assertLess(elapsed, 3.0, "took %.2fs with an open stdin pipe" % elapsed)


# ---------------------------------------------------------------------------
# It must never break a shell.
# ---------------------------------------------------------------------------

class NeverBreaksTheShell(SandboxCase):
    def assert_silent_ok(self, proc, label):
        self.assertEqual(0, proc.returncode, "%s exited %d" % (label, proc.returncode))
        self.assertEqual(b"", proc.stdout, "%s printed %r" % (label, proc.stdout))

    def test_missing_directory_is_silent(self):
        self.assert_silent_ok(self.sb.pet("--dir", self.sb.path("nope", "deeper")), "missing dir")

    def test_bare_repository_is_silent(self):
        bare = self.sb.path("bare.git")
        os.makedirs(bare)
        self.sb.git(bare, "init", "-q", "--bare")
        self.assert_silent_ok(self.sb.pet(cwd=bare), "bare repo")

    def test_garbage_stdin_does_not_crash(self):
        r = self.sb.new_repo("garbage")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        for payload in (b"not json at all", b"{", b"[1,2,3]", b"\xff\xfe\x00", b'{"workspace":7}'):
            proc = self.sb.pet(cwd=r, stdin=payload)
            self.assertEqual(0, proc.returncode, "stdin %r exited %d" % (payload, proc.returncode))
            self.assertIn(b"fed", proc.stdout, "stdin %r should fall back to cwd" % payload)

    def test_unwritable_state_dir_does_not_crash(self):
        r = self.sb.new_repo("unwritable")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        blocker = self.sb.path("blocker")
        with open(blocker, "w") as fh:  # a file where the state dir should be
            fh.write("not a directory\n")
        proc = self.sb.pet(
            "--dir", r,
            env={"REPO_PET_HOME": os.path.join(blocker, "sub"), "REPO_PET_TTL_MS": "2000"},
        )
        self.assertEqual(0, proc.returncode)
        self.assertIn(b"fed", proc.stdout)

    def test_corrupt_cache_and_state_files_are_ignored(self):
        r = self.sb.new_repo("corrupt")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        state_dir = os.path.join(self.sb.home, "petstate")
        os.makedirs(state_dir, exist_ok=True)
        key = petmod.key_for(r)
        with open(os.path.join(state_dir, "cache-" + key), "w") as fh:
            fh.write("garbage garbage garbage\n")
        with open(os.path.join(state_dir, "state-" + key), "w") as fh:
            fh.write("\x00\x01nonsense\n")
        proc = self.sb.pet("--dir", r, env={"REPO_PET_TTL_MS": "2000"})
        self.assertEqual(0, proc.returncode)
        self.assertIn(b"fed", proc.stdout)

    def test_unknown_flags_are_ignored(self):
        r = self.sb.new_repo("flags")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        proc = self.sb.pet("--dir", r, "--some-future-flag", "-Q")
        self.assertEqual(0, proc.returncode)
        self.assertIn(b"fed", proc.stdout)

    def test_brand_new_repo_with_no_commits(self):
        r = self.sb.new_repo("empty")
        sig = self.sb.signals(r)
        self.assertFalse(sig["has_commits"], sig)
        self.assertIsNone(sig["last_commit_ts"], sig)
        self.assertEqual("newborn", sig["mood"])
        # And still newborn once a file is staged but nothing is committed.
        self.sb.write(r, "f.txt", "x\n")
        self.sb.git(r, "add", "f.txt")
        self.assertEqual("newborn", self.sb.mood(r))


# ---------------------------------------------------------------------------
# Mid-operation repositories.
# ---------------------------------------------------------------------------

class MidOperation(SandboxCase):
    def two_commits(self, name, branch="feature"):
        r = self.sb.new_repo(name, branch=branch)
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.sb.write(r, "g.txt", "two\n")
        self.sb.commit(r, "two")
        return r

    def test_interactive_rebase_in_progress(self):
        r = self.two_commits("mid-rebase")
        self.sb.git(r, "rebase", "-q", "--exec", "false", "HEAD~1", check=False)
        sig = self.sb.signals(r)
        self.assertEqual("rebase", sig["in_progress"])
        self.assertEqual("tangled", sig["mood"])
        self.sb.git(r, "rebase", "--abort", check=False)
        self.assertIsNone(self.sb.signals(r)["in_progress"], "abort must clear the state")
        self.assertNotEqual("tangled", self.sb.mood(r))

    def test_merge_in_progress_without_conflict(self):
        r = self.sb.new_repo("mid-merge", branch="feature")
        self.sb.write(r, "f.txt", "base\n")
        self.sb.commit(r, "base")
        self.sb.git(r, "checkout", "-q", "-b", "side")
        self.sb.write(r, "side.txt", "s\n")
        self.sb.commit(r, "side")
        self.sb.git(r, "checkout", "-q", "feature")
        self.sb.write(r, "mine.txt", "m\n")
        self.sb.commit(r, "mine")
        self.sb.git(r, "merge", "--no-commit", "--no-ff", "side", check=False)
        sig = self.sb.signals(r)
        self.assertEqual("merge", sig["in_progress"])
        self.assertEqual(0, sig["conflicts"], "this merge was supposed to be clean")
        self.assertEqual("tangled", sig["mood"])

    def test_conflict_outranks_a_merge_in_progress(self):
        r = self.sb.new_repo("conflict-rank", branch="feature")
        self.sb.write(r, "f.txt", "base\n")
        self.sb.commit(r, "base")
        self.sb.git(r, "checkout", "-q", "-b", "side")
        self.sb.write(r, "f.txt", "side\n")
        self.sb.commit(r, "side")
        self.sb.git(r, "checkout", "-q", "feature")
        self.sb.write(r, "f.txt", "mine\n")
        self.sb.commit(r, "mine")
        self.sb.git(r, "merge", "side", check=False)
        sig = self.sb.signals(r)
        self.assertEqual(1, sig["conflicts"])
        self.assertEqual("merge", sig["in_progress"])
        self.assertEqual("conflicted", sig["mood"], "conflicted must outrank tangled")

    def test_cherry_pick_and_revert_and_bisect_all_read_as_tangled(self):
        r = self.sb.new_repo("ops", branch="feature")
        self.sb.write(r, "f.txt", "base\n")
        self.sb.commit(r, "base")
        self.sb.git(r, "checkout", "-q", "-b", "side")
        self.sb.write(r, "f.txt", "side\n")
        self.sb.commit(r, "side")
        self.sb.git(r, "checkout", "-q", "feature")
        self.sb.write(r, "f.txt", "mine\n")
        self.sb.commit(r, "mine")
        self.sb.git(r, "cherry-pick", "side", check=False)
        self.assertEqual("cherry-pick", self.sb.signals(r)["in_progress"])
        self.sb.git(r, "cherry-pick", "--abort", check=False)

        self.sb.git(r, "revert", "--no-commit", "HEAD", check=False)
        self.assertEqual("revert", self.sb.signals(r)["in_progress"])
        self.assertEqual("tangled", self.sb.mood(r))
        self.sb.git(r, "revert", "--abort", check=False)
        self.sb.git(r, "checkout", "-q", "--", ".")

        self.sb.git(r, "bisect", "start", check=False)
        self.sb.git(r, "bisect", "bad", check=False)
        self.sb.git(r, "bisect", "good", "HEAD~1", check=False)
        self.assertEqual("bisect", self.sb.signals(r)["in_progress"])
        self.sb.git(r, "bisect", "reset", check=False)


# ---------------------------------------------------------------------------
# Claude Code integration: JSON on stdin.
# ---------------------------------------------------------------------------

class ClaudeCodeInput(SandboxCase):
    def setUp(self):
        super().setUp()
        self.repo = self.sb.new_repo("cc", branch="feature")
        self.sb.write(self.repo, "f.txt", "x\n")
        self.sb.commit(self.repo, "start")
        self.outside = self.sb.path("outside")
        os.makedirs(self.outside)

    def run_with(self, payload):
        return self.sb.pet(cwd=self.outside, stdin=payload.encode("utf-8"))

    def test_workspace_current_dir_wins_over_cwd(self):
        payload = (
            '{"hook_event_name":"Status","session_id":"abc",'
            '"cwd":"%s","model":{"display_name":"Opus"},'
            '"workspace":{"current_dir":"%s","project_dir":"%s"}}'
        ) % (self.outside, self.repo, self.repo)
        proc = self.run_with(payload)
        self.assertEqual(0, proc.returncode)
        self.assertIn(b"fed", proc.stdout, "should have read workspace.current_dir")

    def test_cwd_key_is_used_when_workspace_absent(self):
        proc = self.run_with('{"cwd":"%s"}' % self.repo)
        self.assertEqual(0, proc.returncode)
        self.assertIn(b"fed", proc.stdout)

    def test_project_dir_fallback(self):
        proc = self.run_with('{"workspace":{"project_dir":"%s"}}' % self.repo)
        self.assertIn(b"fed", proc.stdout)

    def test_explicit_dir_beats_stdin(self):
        other = self.sb.new_repo("other", branch="feature")
        self.sb.write(other, "f.txt", "x\n")
        self.sb.commit(other, "old", ago_secs=5 * 86400)
        payload = '{"workspace":{"current_dir":"%s"}}' % self.repo
        proc = self.sb.pet("--dir", other, cwd=self.outside, stdin=payload.encode())
        self.assertIn(b"sleepy", proc.stdout)

    def test_json_pointing_at_non_repo_is_silent(self):
        proc = self.run_with('{"workspace":{"current_dir":"%s"}}' % self.outside)
        self.assertEqual(0, proc.returncode)
        self.assertEqual(b"", proc.stdout)


# ---------------------------------------------------------------------------
# Rendering.
# ---------------------------------------------------------------------------

class Rendering(SandboxCase):
    SAFE_EXTRA = set("·×ω¬°")

    def test_unicode_faces_use_only_safe_single_width_glyphs(self):
        import unicodedata

        for name, uni, _, _, _ in petmod.MOODS:
            for ch in uni:
                if ord(ch) >= 128:
                    self.assertIn(ch, self.SAFE_EXTRA, "mood %s uses risky glyph %r" % (name, ch))
                    self.assertLess(
                        ord(ch), 0x0400, "mood %s glyph %r is outside Latin/Greek" % (name, ch)
                    )
                self.assertNotIn(
                    unicodedata.east_asian_width(ch), ("W", "F"),
                    "mood %s glyph %r is double width" % (name, ch),
                )

    def test_ascii_faces_are_ascii(self):
        for name, _, asc, _, _ in petmod.MOODS:
            asc.encode("ascii")  # raises if it is not

    def test_faces_are_unique(self):
        self.assertEqual(len(petmod.MOODS), len({m[1] for m in petmod.MOODS}))
        self.assertEqual(len(petmod.MOODS), len({m[2] for m in petmod.MOODS}))

    def test_every_mood_has_a_known_colour_and_a_rule(self):
        for name, _, _, hue, rule in petmod.MOODS:
            self.assertIn(hue, petmod.COLORS, "mood %s has an unknown colour" % name)
            self.assertTrue(rule.strip(), "mood %s has no rule text" % name)

    def test_ascii_flag_and_env_produce_ascii_output(self):
        r = self.sb.new_repo("ascii")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        for args, env in ((("--ascii",), {}), ((), {"REPO_PET_ASCII": "1"})):
            proc = self.sb.pet("--dir", r, *args, env=env)
            proc.stdout.decode("ascii")  # raises on any non-ASCII byte
            self.assertEqual(b"(.w.) fed\n", proc.stdout)

    def test_ascii_fallback_when_stdout_cannot_encode(self):
        r = self.sb.new_repo("latin")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        proc = self.sb.pet("--dir", r, env={"PYTHONIOENCODING": "ascii"})
        self.assertEqual(0, proc.returncode)
        self.assertEqual(b"(.w.) fed\n", proc.stdout)

    def test_face_only_and_color_modes(self):
        r = self.sb.new_repo("render")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.assertEqual("(·ω·)\n", self.sb.pet("--dir", r, "--face-only").stdout.decode())
        plain = self.sb.pet("--dir", r).stdout.decode()
        self.assertEqual("(·ω·) fed\n", plain)
        colored = self.sb.pet("--dir", r, "--color", "always", env={"NO_COLOR": ""}).stdout.decode()
        self.assertTrue(colored.startswith("\033[32m"), repr(colored))
        self.assertTrue(colored.rstrip("\n").endswith("\033[0m"), repr(colored))
        self.assertEqual(plain, self.sb.pet("--dir", r, "--color", "never").stdout.decode())

    def test_no_color_env_suppresses_color(self):
        r = self.sb.new_repo("nocolor")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        out = self.sb.pet("--dir", r, "--color", "always", env={"NO_COLOR": "1"}).stdout
        self.assertNotIn(b"\033", out)

    def test_why_and_moods_output(self):
        r = self.sb.new_repo("why")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        why = self.sb.pet("--dir", r, "--why").stdout.decode()
        self.assertIn("fed:", why)
        self.assertIn("clean tree", why)
        table = self.sb.pet("--moods").stdout.decode()
        for name, _, _, _, rule in petmod.MOODS:
            self.assertIn(name, table)
            self.assertIn(rule, table)


# ---------------------------------------------------------------------------
# Caching and the runtime budget.
# ---------------------------------------------------------------------------

class CacheAndSpeed(SandboxCase):
    def busy_repo(self, name="busy", dirs=8, per_dir=25):
        r = self.sb.new_repo(name, branch="feature")
        for d in range(dirs):
            for i in range(per_dir):
                self.sb.write(r, "src/d%02d/f%02d.txt" % (d, i), "line\n" * 40)
        self.sb.commit(r, "seed")
        self.sb.write(r, "src/d00/f00.txt", "edited\n")
        return r

    def test_cache_hit_returns_stale_mood_then_expires(self):
        r = self.sb.new_repo("cache", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        env = {"REPO_PET_TTL_MS": "60000"}
        self.assertEqual(b"(.w.) fed\n", self.sb.pet("--dir", r, "--ascii", env=env).stdout)
        self.sb.write(r, "f.txt", "dirty now\n")
        self.assertEqual(
            b"(.w.) fed\n",
            self.sb.pet("--dir", r, "--ascii", env=env).stdout,
            "a fresh cache entry should still be used",
        )
        self.assertEqual(
            b"(.o.) working\n",
            self.sb.pet("--dir", r, "--ascii", "--no-cache", env=env).stdout,
            "--no-cache must bypass the cache",
        )
        time.sleep(0.05)
        self.assertEqual(
            b"(.o.) working\n",
            self.sb.pet("--dir", r, "--ascii", env={"REPO_PET_TTL_MS": "20"}).stdout,
            "an expired cache entry must be recomputed",
        )

    def test_a_commit_invalidates_the_cache_immediately(self):
        """Waiting out the TTL to notice your own commit would feel broken."""
        r = self.sb.new_repo("invalidate", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.sb.write(r, "f.txt", "edited\n")
        env = {"REPO_PET_TTL_MS": "600000"}
        self.assertEqual(b"(.o.) working\n", self.sb.pet("--dir", r, "--ascii", env=env).stdout)
        self.sb.commit(r, "committed it")
        self.assertEqual(
            b"(.w.) fed\n",
            self.sb.pet("--dir", r, "--ascii", env=env).stdout,
            "the cache should have been invalidated by the index and HEAD changing",
        )

    def test_cache_is_per_repository(self):
        a = self.sb.new_repo("cache-a", branch="feature")
        self.sb.write(a, "f.txt", "x\n")
        self.sb.commit(a, "start")
        b = self.sb.new_repo("cache-b", branch="feature")
        self.sb.write(b, "f.txt", "x\n")
        self.sb.commit(b, "old", ago_secs=5 * 86400)
        env = {"REPO_PET_TTL_MS": "60000"}
        self.assertIn(b"fed", self.sb.pet("--dir", a, env=env).stdout)
        self.assertIn(b"sleepy", self.sb.pet("--dir", b, env=env).stdout)

    def measure(self, args, env, stdin=b"", runs=21):
        samples = []
        for _ in range(runs):
            start = time.perf_counter()
            proc = self.sb.pet(*args, env=env, stdin=stdin)
            samples.append((time.perf_counter() - start) * 1000.0)
            self.assertEqual(0, proc.returncode)
            self.assertTrue(proc.stdout.strip())
        samples.sort()
        return samples[len(samples) // 2], samples[-1]

    def test_runtime_stays_inside_the_budget(self):
        r = self.busy_repo()
        cold, cold_max = self.measure(("--dir", r), {"REPO_PET_TTL_MS": "0"})
        warm, warm_max = self.measure(("--dir", r), {"REPO_PET_TTL_MS": "60000"})
        payload = ('{"workspace":{"current_dir":"%s"}}' % r).encode()
        piped, piped_max = self.measure((), {"REPO_PET_TTL_MS": "0"}, stdin=payload)
        sys.stderr.write(
            "\n  200 file repo, 21 runs (median / slowest, ms):"
            "\n    cold, no cache      %5.1f / %5.1f"
            "\n    warm, cache hit     %5.1f / %5.1f"
            "\n    cold, JSON on stdin %5.1f / %5.1f\n"
            % (cold, cold_max, warm, warm_max, piped, piped_max)
        )
        for label, value in (("cold", cold), ("warm", warm), ("stdin", piped)):
            self.assertLess(
                value, BUDGET_MS,
                "%s median %.1f ms exceeds the %.0f ms budget" % (label, value, BUDGET_MS),
            )

    def test_a_huge_repository_stays_inside_the_budget(self):
        r = self.busy_repo("huge", dirs=100, per_dir=40)
        count = len(self.sb.git(r, "ls-files").stdout.splitlines())
        self.assertGreaterEqual(count, 4000, "the huge repo fixture did not get built")
        cold, cold_max = self.measure(("--dir", r), {"REPO_PET_TTL_MS": "0"}, runs=11)
        warm, warm_max = self.measure(("--dir", r), {"REPO_PET_TTL_MS": "60000"}, runs=11)
        sys.stderr.write(
            "\n  %d file repo, 11 runs (median / slowest, ms):"
            "\n    cold, no cache      %5.1f / %5.1f"
            "\n    warm, cache hit     %5.1f / %5.1f\n"
            % (count, cold, cold_max, warm, warm_max)
        )
        self.assertLess(warm, BUDGET_MS, "warm median %.1f ms on a huge repo" % warm)
        self.assertLess(cold, 250.0, "cold median %.1f ms on a huge repo" % cold)

    def test_gather_itself_is_cheap(self):
        """The git work alone, without interpreter startup, over a 200 file repo."""
        r = self.busy_repo("bench")
        proc = self.sb.pet("--bench", "20", "--dir", r)
        self.assertEqual(0, proc.returncode)
        text = proc.stdout.decode()
        median = float(re.search(r"median ([\d.]+) ms", text).group(1))
        sys.stderr.write("  gather median %.1f ms\n" % median)
        self.assertLess(median, 25.0, text)


# ---------------------------------------------------------------------------
# Documentation has to match the code, or the mood table is not a contract.
# ---------------------------------------------------------------------------

class DocsMatchCode(unittest.TestCase):
    def readme_rows(self):
        with open(README, encoding="utf-8") as fh:
            body = fh.read()
        start = body.index("<!-- mood-table-start -->")
        end = body.index("<!-- mood-table-end -->")
        rows = []
        for line in body[start:end].splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            # Data rows are numbered. The header and the separator are not.
            if len(cells) == 5 and cells[0].isdigit():
                rows.append(cells)
        self.assertTrue(rows, "no mood rows parsed out of README.md")
        return rows

    def test_readme_documents_every_mood_in_order(self):
        rows = self.readme_rows()
        self.assertEqual(
            [m[0] for m in petmod.MOODS],
            [r[1].strip("`") for r in rows],
            "README mood table is out of sync with MOODS",
        )

    def test_readme_faces_and_rules_match(self):
        for row, mood in zip(self.readme_rows(), petmod.MOODS):
            self.assertEqual(mood[1], row[2].strip("`"), "face mismatch for %s" % mood[0])
            self.assertEqual(mood[2], row[3].strip("`"), "ascii face mismatch for %s" % mood[0])
            self.assertEqual(mood[4], row[4], "rule text mismatch for %s" % mood[0])

    def test_readme_precedence_numbers_are_sequential(self):
        rows = self.readme_rows()
        self.assertEqual([str(i + 1) for i in range(len(rows))], [r[0] for r in rows])

    def test_no_home_directory_paths_are_committed(self):
        """A committed /home/<user>/... string is both private and unportable."""
        listing = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=HERE, stdout=subprocess.PIPE, check=True,
        )
        names = [n for n in listing.stdout.decode().split("\0") if n]
        self.assertTrue(names, "git ls-files returned nothing")
        pattern = re.compile(r"/(home|Users)/[A-Za-z0-9._-]+/")
        offenders = []
        for name in names:
            full = os.path.join(HERE, name)
            try:
                with open(full, "r", encoding="utf-8", errors="ignore") as fh:
                    body = fh.read()
            except OSError:
                continue
            if pattern.search(body):
                offenders.append(name)
        self.assertEqual([], offenders, "home directory paths found in tracked files")


class DocsMatchThePage(unittest.TestCase):
    """docs/index.html is a mood reference, so it has to list the same moods."""

    def setUp(self):
        page = os.path.join(HERE, "docs", "index.html")
        if not os.path.exists(page):
            self.fail("docs/index.html is missing")
        with open(page, encoding="utf-8") as fh:
            self.body = fh.read()

    def test_page_lists_every_mood_with_its_face_and_rule(self):
        for name, uni, asc, _, rule in petmod.MOODS:
            self.assertIn(name, self.body, "docs page is missing mood %s" % name)
            self.assertIn(uni, self.body, "docs page is missing face for %s" % name)
            self.assertIn(asc, self.body, "docs page is missing ascii face for %s" % name)
            self.assertIn(rule, self.body, "docs page is missing the rule for %s" % name)

    def test_page_has_no_remote_assets(self):
        for bad in ("http://", "https://cdn", "src=\"//", "@import url(http"):
            self.assertNotIn(bad, self.body, "docs page reaches out to %s" % bad)

    def test_page_supports_both_theme_mechanisms(self):
        self.assertIn("prefers-color-scheme: dark", self.body)
        self.assertIn(':root[data-theme="dark"]', self.body)
        self.assertIn(':root[data-theme="light"]', self.body)


# ---------------------------------------------------------------------------
# The tests subcommand.
# ---------------------------------------------------------------------------

class TestResultMarker(SandboxCase):
    def setUp(self):
        super().setUp()
        self.repo = self.sb.new_repo("marker", branch="feature")
        self.sb.write(self.repo, "f.txt", "x\n")
        self.sb.commit(self.repo, "start")

    def test_record_pass_then_fail(self):
        self.assertEqual("fed", self.sb.mood(self.repo))
        self.assertEqual(0, self.sb.pet("tests", "pass", "--dir", self.repo).returncode)
        self.assertEqual("ecstatic", self.sb.mood(self.repo))
        self.assertEqual(0, self.sb.pet("tests", "fail", "--dir", self.repo).returncode)
        self.assertEqual("glum", self.sb.mood(self.repo))

    def test_a_recorded_pass_does_not_survive_the_tree_going_dirty(self):
        self.sb.pet("tests", "pass", "--dir", self.repo)
        self.assertEqual("ecstatic", self.sb.mood(self.repo))
        self.sb.write(self.repo, "f.txt", "edited\n")
        self.assertEqual("working", self.sb.mood(self.repo))

    def test_marker_expires(self):
        self.sb.pet("tests", "pass", "--dir", self.repo)
        self.assertEqual(
            "fed",
            self.sb.mood(self.repo, env={"REPO_PET_TESTS_SECS": "0"}),
        )

    def test_clear_removes_marker(self):
        self.sb.pet("tests", "fail", "--dir", self.repo)
        self.assertEqual("glum", self.sb.mood(self.repo))
        self.assertEqual(0, self.sb.pet("tests", "clear", "--dir", self.repo).returncode)
        self.assertEqual("fed", self.sb.mood(self.repo))

    def test_marker_lives_inside_git_dir(self):
        self.sb.pet("tests", "pass", "--dir", self.repo)
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".git", "repo-pet-tests")))
        status = self.sb.git(self.repo, "status", "--porcelain")
        self.assertEqual(b"", status.stdout, "the marker must not dirty the work tree")

    def test_bad_usage_exits_nonzero_without_touching_the_repo(self):
        self.assertEqual(2, self.sb.pet("tests").returncode)
        self.assertEqual(2, self.sb.pet("tests", "maybe", "--dir", self.repo).returncode)
        plain = self.sb.path("plain")
        os.makedirs(plain)
        self.assertEqual(1, self.sb.pet("tests", "pass", "--dir", plain).returncode)


# ---------------------------------------------------------------------------
# Signal reading details that the mood table depends on.
# ---------------------------------------------------------------------------

class SignalDetails(SandboxCase):
    def json_for(self, repo, *extra, **kw):
        return self.sb.signals(repo, *extra, **kw)

    def test_linked_worktree_is_understood(self):
        r = self.sb.new_repo("wt", branch="main")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        linked = self.sb.path("wt-linked")
        self.sb.git(r, "worktree", "add", "-q", "-b", "side", linked)
        sig = self.json_for(linked)
        self.assertEqual("side", sig["branch"])
        self.assertEqual(linked, sig["root"], "root should be the linked work tree")
        self.assertEqual(0, sig["dirty"])
        # The stash reflog lives in the common dir, which the linked tree must reach.
        self.sb.write(linked, "f.txt", "y\n")
        self.sb.git(linked, "stash", "push", "-q")
        self.assertEqual(1, self.json_for(linked)["stash"])

    def test_stash_depth_read_from_reflog(self):
        r = self.sb.new_repo("stash", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        self.assertEqual(0, self.json_for(r)["stash"])
        self.sb.write(r, "f.txt", "one\n")
        self.sb.git(r, "stash", "push", "-q")
        self.assertEqual(1, self.json_for(r)["stash"])
        self.assertNotEqual("hoarding", self.json_for(r)["mood"], "one stash is not hoarding")
        for i in range(2):
            self.sb.write(r, "f.txt", "more %d\n" % i)
            self.sb.git(r, "stash", "push", "-q")
        self.assertEqual(3, self.json_for(r)["stash"])
        self.assertEqual("hoarding", self.json_for(r)["mood"])

    def test_default_branch_from_origin_head(self):
        up = self.sb.path("dflt.git")
        os.makedirs(up)
        self.sb.git(up, "init", "-q", "--bare")
        self.sb.git(up, "symbolic-ref", "HEAD", "refs/heads/trunkline")
        seed = self.sb.path("dflt-seed")
        self.sb.git(self.sb.root, "clone", "-q", up, seed)
        self.sb.git(seed, "symbolic-ref", "HEAD", "refs/heads/trunkline")
        self.sb.write(seed, "f.txt", "x\n")
        self.sb.commit(seed, "start")
        self.sb.git(seed, "push", "-q", "-u", "origin", "trunkline")
        clone = self.sb.path("dflt-clone")
        self.sb.git(self.sb.root, "clone", "-q", up, clone)
        sig = self.json_for(clone)
        self.assertEqual("trunkline", sig["default_branch"])
        self.assertTrue(sig["on_default"], sig)
        self.sb.write(clone, "f.txt", "dirty\n")
        self.assertEqual("nervous", self.json_for(clone)["mood"])

    def test_detached_head_is_not_treated_as_default(self):
        r = self.sb.new_repo("detached", branch="main")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "one")
        self.sb.write(r, "f.txt", "y\n")
        self.sb.commit(r, "two")
        self.sb.git(r, "checkout", "-q", "HEAD~1")
        sig = self.json_for(r)
        self.assertTrue(sig["detached"])
        self.assertFalse(sig["on_default"])
        self.assertEqual("adrift", sig["mood"])

    def test_staged_unstaged_and_untracked_are_counted_separately(self):
        r = self.sb.new_repo("counts", branch="feature")
        self.sb.write(r, "f.txt", "x\n")
        self.sb.write(r, "g.txt", "x\n")
        self.sb.commit(r, "start")
        sig = self.json_for(r)
        self.assertEqual((0, 0, 0, 0), (sig["staged"], sig["unstaged"], sig["untracked"], sig["dirty"]))

        self.sb.write(r, "untracked.txt", "u\n")
        sig = self.json_for(r)
        self.assertEqual((0, 0, 1, 1), (sig["staged"], sig["unstaged"], sig["untracked"], sig["dirty"]))

        self.sb.write(r, "f.txt", "modified\n")
        self.sb.git(r, "add", "f.txt")
        sig = self.json_for(r)
        self.assertEqual((1, 0, 1, 2), (sig["staged"], sig["unstaged"], sig["untracked"], sig["dirty"]))

        self.sb.write(r, "g.txt", "modified but not staged\n")
        sig = self.json_for(r)
        self.assertEqual((1, 1, 1, 3), (sig["staged"], sig["unstaged"], sig["untracked"], sig["dirty"]))

        # One file both staged and further edited counts once in each column.
        self.sb.write(r, "f.txt", "staged then edited again\n")
        sig = self.json_for(r)
        self.assertEqual((1, 2, 1, 4), (sig["staged"], sig["unstaged"], sig["untracked"], sig["dirty"]))

    def test_ahead_count_drives_eager_then_anxious(self):
        up = self.sb.path("ahead.git")
        os.makedirs(up)
        self.sb.git(up, "init", "-q", "--bare")
        self.sb.git(up, "symbolic-ref", "HEAD", "refs/heads/main")
        seed = self.sb.path("ahead-seed")
        self.sb.git(self.sb.root, "clone", "-q", up, seed)
        self.sb.git(seed, "symbolic-ref", "HEAD", "refs/heads/main")
        self.sb.write(seed, "f.txt", "a\n")
        self.sb.commit(seed, "a")
        self.sb.git(seed, "push", "-q", "-u", "origin", "main")
        clone = self.sb.path("ahead-clone")
        self.sb.git(self.sb.root, "clone", "-q", up, clone)
        self.sb.git(clone, "checkout", "-q", "-b", "work", "--track", "origin/main")

        seen = []
        for i in range(6):
            sig = self.json_for(clone)
            seen.append((sig["ahead"], sig["mood"]))
            self.sb.write(clone, "n%02d.txt" % i, "x\n")
            self.sb.commit(clone, "n%d" % i)
        self.assertEqual(
            [(0, "fed"), (1, "eager"), (2, "eager"), (3, "eager"), (4, "eager"), (5, "anxious")],
            seen,
        )

    def test_behind_outranks_ahead(self):
        clone = upstream_clone(
            self.sb, "diverged", extra_local_commits=6, fetch_remote_commit=True
        )
        sig = self.json_for(clone)
        self.assertGreater(sig["behind"], 0, sig)
        self.assertGreaterEqual(sig["ahead"], 6, sig)
        self.assertEqual("curious", sig["mood"], "behind should win over ahead")

    def test_rewrite_flag_clears_after_the_window(self):
        r = self.sb.new_repo("fade", branch="feature")
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.sb.write(r, "f.txt", "two\n")
        self.sb.commit(r, "two")
        self.json_for(r)
        self.sb.git(r, "reset", "--hard", "-q", "HEAD~1")
        self.assertTrue(self.json_for(r)["rewritten"])
        self.assertTrue(self.json_for(r)["rewritten"], "the flag should persist for its window")
        self.assertFalse(
            self.json_for(r, env={"REPO_PET_DIZZY_SECS": "0"})["rewritten"],
            "the flag must age out",
        )

    def test_ordinary_new_commit_is_not_a_rewrite(self):
        r = self.sb.new_repo("nofade", branch="feature")
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.json_for(r)
        self.sb.write(r, "f.txt", "two\n")
        self.sb.commit(r, "two")
        sig = self.json_for(r)
        self.assertFalse(sig["rewritten"], "a fast forward commit must not read as a rewrite")
        self.assertEqual("fed", sig["mood"])

    def test_switching_branches_is_not_a_rewrite(self):
        """Checking out a sibling branch moves HEAD sideways without rewriting anything."""
        r = self.sb.new_repo("switch", branch="feature")
        self.sb.write(r, "f.txt", "base\n")
        self.sb.commit(r, "base")
        self.sb.git(r, "checkout", "-q", "-b", "other")
        self.sb.write(r, "other.txt", "o\n")
        self.sb.commit(r, "other")
        self.json_for(r)  # remember the tip of "other"
        self.sb.git(r, "checkout", "-q", "feature")
        sig = self.json_for(r)
        self.assertFalse(sig["rewritten"], "a branch switch must not read as a rewrite")
        self.assertEqual("fed", sig["mood"])

    def test_amend_reads_as_a_rewrite(self):
        r = self.sb.new_repo("amend", branch="feature")
        self.sb.write(r, "f.txt", "one\n")
        self.sb.commit(r, "one")
        self.json_for(r)
        self.sb.write(r, "f.txt", "one and a half\n")
        self.sb.git(r, "add", "-A")
        self.sb.git(r, "commit", "-q", "--amend", "-m", "one, again")
        sig = self.json_for(r)
        self.assertTrue(sig["rewritten"], "amend rewrites the tip")
        self.assertEqual("dizzy", sig["mood"])

    def test_subdirectory_finds_the_repository_root(self):
        r = self.sb.new_repo("nested", branch="feature")
        deep = os.path.join(r, "a", "b", "c")
        os.makedirs(deep)
        self.sb.write(r, "f.txt", "x\n")
        self.sb.commit(r, "start")
        proc = self.sb.pet(cwd=deep)
        self.assertIn(b"fed", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
