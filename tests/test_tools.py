"""Tests for bin/install and the project tools (project/bin/pr, test-run),
each in a temporary directory.

Run: python3 -m unittest discover -s tests   (from the repository root)
"""
import json
import hashlib
import importlib.util
import marshal
import os
import re
import sys
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from support import PROJECT_BIN, copy_tools, load_tool

HERE = Path(__file__).resolve().parent.parent
INSTALL = HERE / "bin" / "install"
N_SKILLS = len([d for d in (HERE / "project" / "skills").iterdir() if d.is_dir()])

# A calling Git (rebase --exec, a hook) exports variables such as GIT_DIR that
# would point the tests' git commands at its repository instead of theirs.
for _var in subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True,
                           text=True, check=True).stdout.split():
    os.environ.pop(_var, None)


def run(*args, cwd=None, check=True, env=None, input=None):
    if env is None:
        env = dict(os.environ)
        for key in ("PTT_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                    "CODEX_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
            env.pop(key, None)
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env, input=input)
    if check and r.returncode:
        raise AssertionError(f"{args} failed: {r.stderr}")
    return r


def git(repo, *args):
    return run("git", "-C", str(repo), *args).stdout.strip()


def skill_files(root):
    """Include nested skills reached through directory symlinks."""
    return [Path(directory) / "SKILL.md"
            for directory, _, files in os.walk(root, followlinks=True)
            if "SKILL.md" in files]


def tree_snapshot(root):
    """Include Git files and timestamps, without following directory symlinks."""
    return {p.relative_to(root):
            (p.lstat().st_mode, p.lstat().st_mtime_ns,
             os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
            for p in [root, *root.rglob("*")]}


def message(path, **fields):
    body = "".join(f"{k}: {v}\n" for k, v in fields.items())
    path.write_text(f"---\n{body}---\n\n# text\n")


class Workspace(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.records = self.root / "records"
        (self.records / "bin").mkdir(parents=True)
        copy_tools(self.records / "bin", "pr", "test-run")
        self.pr = self.records / "pr"
        for state in ("open", "merged", "closed"):
            (self.pr / state).mkdir(parents=True)
        (self.pr / "repos").write_text("# name checkout main\ncode code master\n")
        self.code = self.root / "code"
        self.code.mkdir()
        git(self.code, "init", "-q", "-b", "master")
        git(self.code, "config", "user.email", "t@example.org")
        git(self.code, "config", "user.name", "t")
        (self.code / "a").write_text("a\n")
        git(self.code, "add", "a")
        git(self.code, "commit", "-qm", "base")
        self.base = git(self.code, "rev-parse", "HEAD")

    def tearDown(self):
        shutil.rmtree(self.root)

    def pr_cmd(self, *args, check=True):
        return run("python3", str(self.records / "bin" / "pr"), *args, check=check)

    def branch_commit(self, branch):
        git(self.code, "checkout", "-q", "-b", branch)
        (self.code / branch.replace("/", "-")).write_text("x\n")
        git(self.code, "add", "-A")
        git(self.code, "commit", "-qm", branch)
        head = git(self.code, "rev-parse", "HEAD")
        git(self.code, "checkout", "-q", "master")
        return head

    def request(self, state, number, branch, head, *later):
        d = self.pr / state / f"{number}-{branch.replace('/', '-')}"
        d.mkdir()
        message(d / "0001-request.md", request=number, message="0001", kind="request",
                author="requester", title=branch, repo="code", branch=branch,
                base=self.base, head=head)
        for i, fields in enumerate(later, 2):
            message(d / f"{i:04d}-{fields['kind']}.md", request=number, **fields)
        return d

    def test_list_states(self):
        h1 = self.branch_commit("docs/one")
        h2 = self.branch_commit("docs/two")
        h3 = self.branch_commit("docs/three")
        self.request("open", "000001", "docs/one", h1)
        self.request("open", "000002", "docs/two", h2,
                     dict(kind="review", author="reviewer", head=h2, recommendation="changes-requested"))
        self.request("open", "000003", "docs/three", h3,
                     dict(kind="review", author="reviewer", head=h3),
                     dict(kind="decision", author="user", head=h3,
                          decision="changes-requested"))
        out = self.pr_cmd("list").stdout
        self.assertIn("waiting for review", out)
        self.assertIn("waiting for decision", out)
        self.assertIn("waiting for author", out)
        self.assertIn("000002", self.pr_cmd("path", "pr-2").stdout)
        self.assertRegex(out, r"000001\s+open\s+code\s+-\s")

    def test_unknown_repo_flagged(self):
        h = self.branch_commit("docs/x")
        d = self.request("open", "000001", "docs/x", h)
        text = (d / "0001-request.md").read_text().replace("repo: code", "repo: other")
        (d / "0001-request.md").write_text(text)
        self.assertIn("unknown repo 'other'", self.pr_cmd("list").stdout)

    def test_missing_repo_table(self):
        h = self.branch_commit("docs/x")
        self.request("open", "000001", "docs/x", h)
        (self.pr / "repos").unlink()
        r = self.pr_cmd("list", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("repository table", r.stderr)
        self.assertIn("0001-request.md", self.pr_cmd("show", "1").stdout)

    def test_repo_table_comments_and_duplicates(self):
        (self.pr / "repos").write_text("code code master  # the code\n")
        self.assertIn("no open requests", self.pr_cmd("list").stdout)
        (self.pr / "repos").write_text("code code master\ncode other main\n")
        r = self.pr_cmd("list", check=False)
        self.assertIn("listed twice", r.stderr)

    def test_gc_missing_checkout(self):
        h = self.branch_commit("docs/x")
        self.request("closed", "000001", "docs/x", h,
                     dict(kind="decision", author="user", head=h, decision="reject",
                          date="2026-01-01"))
        (self.pr / "repos").write_text("code gone master\n")
        self.assertIn("skip: checkout gone not found", self.pr_cmd("gc", "--days", "0").stdout)

    def test_gc_merged(self):
        head = self.branch_commit("docs/one")
        git(self.code, "tag", "recovery/pre-rebase/docs-one", self.base)
        git(self.code, "tag", "recovery/pre-rebase/docs-one-2", self.base)
        git(self.code, "merge", "-q", "--no-ff", head, "-m", "Merge docs/one (pr 000001)")
        merge = git(self.code, "rev-parse", "HEAD")
        self.request("merged", "000001", "docs/one", head,
                     dict(kind="decision", author="user", head=head, decision="merge",
                          merge_commit=merge, date="2026-01-01"))
        out = self.pr_cmd("gc", "--days", "0").stdout
        self.assertIn("branch -d docs/one", out)
        self.assertIn("tag -d recovery/pre-rebase/docs-one\n", out)
        self.assertIn("tag -d recovery/pre-rebase/docs-one-2\n", out)
        wait = self.pr_cmd("gc").stdout
        self.assertIn("wait:", wait)

    def test_gc_skips_moved_branch(self):
        head = self.branch_commit("docs/one")
        git(self.code, "merge", "-q", "--no-ff", head, "-m", "Merge docs/one (pr 000001)")
        merge = git(self.code, "rev-parse", "HEAD")
        self.request("merged", "000001", "docs/one", head,
                     dict(kind="decision", author="user", head=head, decision="merge",
                          merge_commit=merge, date="2026-01-01"))
        git(self.code, "checkout", "-q", "docs/one")
        (self.code / "b").write_text("b\n")
        git(self.code, "add", "b")
        git(self.code, "commit", "-qm", "later")
        git(self.code, "checkout", "-q", "master")
        self.assertIn("moved to", self.pr_cmd("gc", "--days", "0").stdout)

    def test_gc_rejected_archives(self):
        head = self.branch_commit("docs/no")
        self.request("closed", "000001", "docs/no", head,
                     dict(kind="decision", author="user", head=head, decision="reject",
                          date="2026-01-01"))
        out = self.pr_cmd("gc", "--days", "0").stdout
        self.assertIn(f"tag archive/pr-000001 {head}", out)
        self.assertIn("branch -D docs/no", out)

    def test_gc_finds_merge_by_message(self):
        head = self.branch_commit("docs/one")
        git(self.code, "merge", "-q", "--no-ff", head, "-m", "Merge docs/one (pr 000001)")
        self.request("merged", "000001", "docs/one", head,
                     dict(kind="decision", author="user", head=head, decision="merge",
                          date="2026-01-01"))
        self.assertIn("branch -d docs/one", self.pr_cmd("gc", "--days", "0").stdout)

    def test_gc_rejected_without_branch_keeps_archive(self):
        head = self.branch_commit("docs/no")
        git(self.code, "tag", "recovery/pre-rebase/docs-no", head)
        git(self.code, "branch", "-D", "docs/no")
        self.request("closed", "000001", "docs/no", head,
                     dict(kind="decision", author="user", head=head, decision="reject",
                          date="2026-01-01"))
        out = self.pr_cmd("gc", "--days", "0").stdout
        self.assertIn(f"tag archive/pr-000001 {head}", out)
        self.assertLess(out.index("tag archive/pr-000001"),
                        out.index("tag -d recovery/pre-rebase/docs-no"))

    def test_gc_rejected_head_missing_blocks(self):
        self.request("closed", "000001", "docs/gone", "0" * 40,
                     dict(kind="decision", author="user", head="0" * 40, decision="reject",
                          date="2026-01-01"))
        git(self.code, "tag", "recovery/pre-rebase/docs-gone", self.base)
        out = self.pr_cmd("gc", "--days", "0").stdout
        self.assertIn("nothing to archive", out)
        self.assertNotIn("tag -d", out)

    def test_gc_slug_collision(self):
        h1 = self.branch_commit("a/b")
        h2 = self.branch_commit("a-b")
        for n, (b, h) in enumerate((("a/b", h1), ("a-b", h2)), 1):
            git(self.code, "merge", "-q", "--no-ff", h, "-m", f"Merge {b} (pr 00000{n})")
            self.request("merged", f"00000{n}", b, h,
                         dict(kind="decision", author="user", head=h, decision="merge",
                              date="2026-01-01"))
        git(self.code, "tag", "recovery/pre-rebase/a-b", self.base)
        out = self.pr_cmd("gc", "--days", "0").stdout
        self.assertIn("branch -d a/b", out)
        self.assertIn("branch -d a-b", out)
        self.assertIn("tag -d recovery/pre-rebase/a-b", out)
        # an open request on one of the two keeps the shared tag
        h3 = self.branch_commit("a/c")
        d = self.request("open", "000003", "a-b", h3)
        out = self.pr_cmd("gc", "--days", "0").stdout
        self.assertNotIn("tag -d recovery/pre-rebase/a-b", out)

    def test_gc_worktree_removal_and_dirty_skip(self):
        head = self.branch_commit("docs/wt")
        git(self.code, "merge", "-q", "--no-ff", head, "-m", "Merge docs/wt (pr 000001)")
        wt = self.root / "worktrees" / "wt"
        git(self.code, "worktree", "add", "-q", str(wt), "docs/wt")
        self.request("merged", "000001", "docs/wt", head,
                     dict(kind="decision", author="user", head=head, decision="merge",
                          date="2026-01-01"))
        self.assertIn(f"worktree remove {wt}", self.pr_cmd("gc", "--days", "0").stdout)
        (wt / "scratch").write_text("x\n")
        self.assertIn("has changes", self.pr_cmd("gc", "--days", "0").stdout)

    def test_run_record_root_option(self):
        target = self.root / "deep" / "runs"
        out = run("python3", str(self.records / "bin" / "test-run"), "new", str(self.code),
                  "--root", str(target)).stdout.strip()
        self.assertEqual(Path(out).parent, target)

    def test_run_record(self):
        out = run("python3", str(self.records / "bin" / "test-run"), "new",
                  str(self.code)).stdout.strip()
        rec = Path(out)
        self.assertEqual(rec.parent, self.root / "test-runs")
        self.assertTrue(rec.name.endswith("-" + self.base[:7]))
        text = (rec / "run.md").read_text()
        self.assertIn(f"commit: {self.base}", text)
        self.assertIn("worktree_clean: yes", text)
        self.assertIn("by: unknown", text)
        self.assertIn("builds: []\n", text)

    def records_with_ptt(self):
        """Make the records directory a ptt records repository."""
        copy_tools(self.records / "bin", "ptt")
        root = self.records / "tasks" / "open" / "T0000-design"
        root.mkdir(parents=True)
        shutil.copy(HERE / "templates" / "root-charter.md", root / "charter.md")
        git(self.records, "init", "-q", "-b", "master")
        git(self.records, "config", "user.email", "t@example.org")
        git(self.records, "config", "user.name", "t")
        git(self.records, "add", "-A")
        git(self.records, "commit", "-qm", "init")

    def session_env(self, sid):
        env = dict(os.environ)
        for key in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                    "ANTIGRAVITY_CONVERSATION_ID"):
            env.pop(key, None)
        env["PTT_SESSION_ID"] = sid
        return env

    def test_run_record_by_bound_holder(self):
        self.records_with_ptt()
        env = self.session_env("11111111-2222-3333-4444-555555555555")
        run("python3", str(self.records / "bin" / "ptt"), "take", "designer", env=env)
        out = run("python3", str(self.records / "bin" / "test-run"), "new", str(self.code),
                  env=env).stdout.strip()
        self.assertIn("by: designer-g1\n", (Path(out) / "run.md").read_text())
        other = self.session_env("99999999-2222-3333-4444-555555555555")
        out = run("python3", str(self.records / "bin" / "test-run"), "new", str(self.code),
                  env=other).stdout.strip()
        self.assertIn("by: unknown\n", (Path(out) / "run.md").read_text())



class BytecodeCache(unittest.TestCase):
    """The tools' code is compiled once into XDG_CACHE_HOME/partitur/bytecode/,
    keyed by its source, never into the records (project/bin/lib/partitur_loader.py)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.bin = self.root / "records" / "bin"
        copy_tools(self.bin, "pr")
        self.cache = self.root / "cache"
        self.env = dict(os.environ, XDG_CACHE_HOME=str(self.cache))
        self.env.pop("PYTHONDONTWRITEBYTECODE", None)

    def tearDown(self):
        shutil.rmtree(self.root)

    def pr_help(self, *python, env=None):
        return run(sys.executable, *python, str(self.bin / "pr"), "--help",
                   env=env or self.env).stdout

    def cached(self):
        directory = self.cache / "partitur" / "bytecode"
        return sorted(p.name for p in directory.iterdir()) if directory.is_dir() else []

    def test_cache_is_written_outside_the_records_and_reused(self):
        first = self.pr_help()
        self.assertIn("usage: pr", first)
        files = self.cached()
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0], rf"^pr-[0-9a-f]{{16}}\.{sys.implementation.cache_tag}\.pyc$")
        self.assertEqual(self.pr_help(), first)
        self.assertEqual(self.cached(), files)
        # The second call ran the cached code, not the source.
        path = self.cache / "partitur" / "bytecode" / files[0]
        path.write_bytes(importlib.util.MAGIC_NUMBER
                         + marshal.dumps(compile("print('from the cache')", "pr", "exec")))
        self.assertEqual(self.pr_help(), "from the cache\n")
        records = self.root / "records"
        expected = {"bin", "bin/lib", "bin/pr"}
        expected.update(f"bin/lib/{p.name}" for p in (PROJECT_BIN / "lib").glob("*.py"))
        self.assertEqual({p.relative_to(records).as_posix() for p in records.rglob("*")}, expected)

    def test_copies_of_the_same_code_share_one_file(self):
        self.pr_help()
        other = self.root / "other" / "bin"
        copy_tools(other, "pr")
        run(sys.executable, str(other / "pr"), "--help", env=self.env)
        self.assertEqual(len(self.cached()), 1)
        code = load_tool(other, "pr")["main"].__code__
        self.assertEqual(code.co_filename, str(other / "lib" / "pr.py"))

    def test_changed_code_gets_a_new_file(self):
        self.pr_help()
        code = self.bin / "lib" / "pr.py"
        code.write_text(code.read_text().replace("Read-only helper", "Changed helper", 1))
        self.assertIn("Changed helper", self.pr_help())
        self.assertEqual(len(self.cached()), 2)

    def test_damaged_cache_is_compiled_again(self):
        first = self.pr_help()
        (path,) = (self.cache / "partitur" / "bytecode").iterdir()
        for damaged in (b"", b"not bytecode at all", path.read_bytes()[:40]):
            path.write_bytes(damaged)
            self.assertEqual(self.pr_help(), first)

    def test_unwritable_cache_costs_only_the_compilation(self):
        self.cache.write_text("a file, not a directory\n")
        self.assertIn("usage: pr", self.pr_help())

    def test_nothing_written_when_python_writes_no_bytecode(self):
        self.pr_help("-B")
        self.assertEqual(self.cached(), [])
        self.pr_help(env=dict(self.env, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(self.cached(), [])

    def test_relative_cache_home_falls_back_to_home(self):
        home = self.root / "home"
        self.pr_help(env=dict(self.env, XDG_CACHE_HOME="relative", HOME=str(home)))
        self.assertEqual(len(list((home / ".cache" / "partitur" / "bytecode").iterdir())), 1)


class RunGc(unittest.TestCase):
    """test-run gc: heads, citations, ownership, and static commands."""
    tearDown = Workspace.tearDown
    branch_commit = Workspace.branch_commit
    request = Workspace.request
    records_with_ptt = Workspace.records_with_ptt
    session_env = Workspace.session_env

    def setUp(self):
        Workspace.setUp(self)
        self.records_with_ptt()
        self.runs = self.root / "test-runs"
        self.runs.mkdir()

    def make_run(self, rid, by, branch, commit, checkout=None, files=(), builds=None):
        d = self.runs / rid
        d.mkdir()
        head = "---\n" + f"id: {rid}\n"
        if by is not None:
            head += f"by: {by}\n"
        head += (f"checkout: {checkout or self.code}\nbranch: {branch}\n"
                 f"commit: {commit}\n")
        if isinstance(builds, str):
            head += f"builds: {builds}\n"
        elif builds is not None:
            head += "builds:\n" + "".join(f"  - {path}\n" for path in builds)
        head += "---\n"
        (d / "run.md").write_text(head)
        for f in files:
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text("x" * 5000)
        return d

    def records_commit(self, message="records"):
        git(self.records, "add", "-A")
        git(self.records, "commit", "-qm", message)

    def task(self, place, slug, state_events, text=""):
        d = self.records / "tasks" / place / f"T0001-{slug}"
        d.mkdir(parents=True)
        message(d / "charter.md", task="T0001", kind="worker")
        (d / "charter.md").write_text((d / "charter.md").read_text() + text)
        for n, kind in enumerate(state_events, 1):
            message(d / f"{n:04d}-{kind}.md", by="worker-T0001", event=kind)
        return d

    def gc(self, *args, check=True):
        return run("python3", str(self.records / "bin" / "test-run"), "gc", *args,
                   check=check)

    def commands(self, out):
        tail = out.split("\ncommands")[1]
        return [line.strip() for line in tail.splitlines()
                if line.strip().startswith("rm ")]

    def cited_run(self, files=(), builds=None, by="me"):
        merged = self.branch_commit("feat")
        self.request("merged", "000001", "feat", merged,
                     dict(kind="decision", author="user", head=merged, decision="merge",
                          date="2026-01-01"))
        run_dir = self.make_run("20260101T000000Z-aaaaaaa", by, "feat", merged,
                                files=files, builds=builds)
        (self.records / "evidence.md").write_text(f"Run {run_dir.name}.\n")
        self.records_commit()
        return run_dir

    def test_heads_citations_and_ownership(self):
        merged = self.branch_commit("feat")
        opened = self.branch_commit("wip")
        self.request("merged", "000001", "feat", merged,
                     dict(kind="decision", author="user", head=merged, decision="merge",
                          date="2026-01-01"))
        d = self.request("open", "000002", "wip", opened)
        files = ("log.txt", "build/a.o", "build-rel/b.o", "cmake/CMakeCache.txt",
                 "out/build/c.o", "build/sub/build/nested.o")
        free = self.make_run("20260101T000000Z-aaaaaaa", "me", "feat", merged, files=files)
        by_pr = self.make_run("20260101T000001Z-bbbbbbb", "me", "feat", merged, files=files)
        (d / "0001-request.md").write_text((d / "0001-request.md").read_text()
                                           + "Evidence: run 20260101T000001Z-bbbbbbb.\n")
        by_main = self.make_run("20260101T000002Z-ccccccc", "me", "feat", merged, files=files)
        git(self.code, "commit", "-q", "--allow-empty", "-m",
            "x\n\nRun 20260101T000002Z-ccccccc.")
        by_log = self.make_run("20260101T000003Z-ddddddd", "me", "feat", merged)
        open_run = self.make_run("20260101T000004Z-eeeeeee", "me", "wip", opened)
        other = self.make_run("20260101T000005Z-fffffff", "someone", "feat", merged)
        other_cited = self.make_run("20260101T000008Z-2222222", "someone", "feat", merged,
                                    files=("build/other.o",))
        (d / "0001-request.md").write_text(
            (d / "0001-request.md").read_text()
            + f"Other evidence: run {other_cited.name}.\n")
        legacy = self.make_run("20260101T000006Z-0000000", None, "feat", merged)
        nohead = self.make_run("20260101T000007Z-1111111", "me", "master", self.base)
        self.records_commit("evidence in 20260101T000003Z-ddddddd")
        before = sorted(p for p in self.root.rglob("*"))

        out = self.gc("--as", "me").stdout
        self.assertEqual(sorted(p for p in self.root.rglob("*")), before, "gc removed something")
        cmds = self.commands(out)
        self.assertIn(f"rm -rf -- {free}", cmds)
        for cited in (by_pr, by_main):
            self.assertNotIn(f"rm -rf -- {cited}", cmds)
            for b in ("build", "build-rel", "cmake", "out/build"):
                self.assertIn(f"rm -rf -- {cited / b}", cmds)
            self.assertNotIn(f"{cited / 'build' / 'sub'}", "\n".join(cmds))
        self.assertIn("\ninferred build directories:", out)
        self.assertIn("CMakeCache.txt", out)
        inferred = out.split("\ninferred build directories:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertNotIn(other_cited.name, inferred)
        other_line = next(line for line in out.splitlines() if line.startswith(other_cited.name))
        self.assertIn("nothing (not yours; not inspected)", other_line)
        self.assertIn("pr/open/000002-wip/0001-request.md", out)
        self.assertRegex(out, r"code [0-9a-f]{7}")
        self.assertRegex(out, r"records [0-9a-f]{7}")
        self.assertIn("nothing (cited, no build directory)", out)
        log_line = next(line for line in out.splitlines() if line.startswith(by_log.name))
        self.assertTrue(log_line.rstrip().endswith("-"), log_line)
        for kept in (by_log, open_run, other, other_cited, legacy, nohead):
            self.assertNotIn(str(kept), "\n".join(cmds))
        self.assertIn("nothing (head open)", out)
        self.assertIn("nothing (not yours", out)
        apart = out.split("no head, not cited")[1].split("\ncommands")[0]
        self.assertIn(nohead.name, apart)
        self.assertNotIn(free.name, apart)
        self.assertEqual(len(cmds), 1 + 2 * 4)

        # Without a caller, nothing is anyone's.
        self.assertIn("commands: none", self.gc().stdout)
        # Named paths are the user's direction: listed alone, whatever their by.
        out = self.gc("--as", "me", str(other), str(nohead)).stdout
        self.assertEqual(self.commands(out), [f"rm -rf -- {other}", f"rm -rf -- {nohead}"])
        self.assertNotIn(free.name, out)
        # A request's runs only.
        out = self.gc("--as", "me", "--request", "2").stdout
        self.assertIn(open_run.name, out)
        self.assertNotIn(free.name, out)

    def test_done_requires_settling_the_holders_own_gc_candidates(self):
        owner = "worker-T0001"
        task = self.task("open", "reminder", ["release", "take"])
        cited = self.cited_run(files=["evidence/log"], builds="evidence", by=owner)
        head = self.branch_commit("working")
        self.request("open", "000002", "working", head)
        kept = self.make_run("open-run", owner, "working", head)
        other = self.make_run("other-run", "someone", "feat", self.base)
        self.records_commit()

        inventory = self.gc("--as", owner).stdout
        self.assertEqual(self.commands(inventory), [f"rm -rf -- {cited / 'evidence'}"])
        self.assertIn("nothing (head open)", inventory)
        command = (str(self.records / "bin/ptt"), "done", "1", "--as", owner)
        refused = run(*command, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(str(cited / "evidence"), refused.stderr.splitlines())
        self.assertNotIn(kept.name, refused.stderr)
        self.assertNotIn(other.name, refused.stderr)
        self.assertFalse(list(task.glob("*-done.md")))

        record = cited / "run.md"
        record.write_text(record.read_text().replace("builds: evidence", "builds: []")
                          + "\nCorrection: evidence/log is cited and retained.\n")
        self.assertEqual(self.commands(self.gc("--as", owner).stdout), [])
        result = run(*command)
        self.assertTrue(result.stdout.startswith("reported;"))
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
        for detail in (cited.name, kept.name, "commands", "ask before removing"):
            self.assertNotIn(detail, result.stdout + result.stderr)
        self.assertIn("event: done", git(self.records, "show",
                                         f"HEAD:{task.relative_to(self.records)}/0003-done.md"))
        self.assertTrue((cited / "evidence/log").is_file())

    def test_done_without_owned_runs_prints_no_list(self):
        self.task("open", "reminder", ["release", "take"])
        self.records_commit()
        out = run("python3", str(self.records / "bin/ptt"), "done", "1",
                  "--as", "worker-T0001").stdout
        self.assertIn("reported;", out)
        self.assertNotIn("commands", out)
        self.assertNotIn("ask before removing", out)

    def test_detailed_inventory_visits_only_eligible_trees_once(self):
        cited = self.cited_run(files=["build/a", "cmake/CMakeCache.txt", "keep/log"])
        head = self.branch_commit("working")
        self.request("open", "000002", "working", head)
        self.make_run("open-run", "me", "working", head, files=["build/a"])
        self.make_run("foreign-run", "other", "feat", self.base, files=["build/a"])
        tool = load_tool(self.records / "bin", "test-run")
        with patch("os.scandir", wraps=os.scandir) as scan:
            runs = list(tool["owned_inventory"]("me"))
        record = next(r for r in runs if r.path == cited)
        self.assertEqual({t.path for t in record.targets}, {cited / "build", cited / "cmake"})
        visits = [Path(c.args[0]) for c in scan.call_args_list
                  if self.runs in Path(c.args[0]).parents]
        expected = [cited, cited / "build", cited / "cmake", cited / "keep"]
        self.assertCountEqual(visits, expected)
        from argparse import Namespace
        args = Namespace(as_="me", paths=[], request=None, root=self.runs)
        with patch("os.scandir", wraps=os.scandir) as scan:
            tool["plan"](args)
        self.assertCountEqual([Path(c.args[0]) for c in scan.call_args_list
                               if self.runs in Path(c.args[0]).parents], expected)

    def test_status_json_with_review_and_cleanup_decisions(self):
        owner = "worker-T0001"
        finished = self.branch_commit("finished")
        self.request("merged", "000001", "finished", finished)
        self.make_run("20260101T000000Z-aaaaaaa", owner, "finished", finished)
        pending = self.branch_commit("pending")
        self.request("open", "000002", "pending", pending,
                     dict(kind="review", author="reviewer", head=pending, recommendation="merge"))
        self.records_commit()

        state = json.loads(run("python3", str(self.records / "bin/ptt"), "status", "--json").stdout)
        self.assertEqual(state["format"], 2)
        with_cleanup = json.loads(run("python3", str(self.records / "bin/ptt"), "status", "--json",
                                      "--cleanup").stdout)
        row, = [r for r in with_cleanup["rows"] if "count" in (r["detail"] or {})]
        self.assertEqual(state, dict(with_cleanup, rows=[r for r in with_cleanup["rows"] if r != row]))
        state = with_cleanup
        details = {row["item"]: row["detail"] for row in state["rows"]}
        self.assertEqual(details[f"{owner} has 1 run record to clean up"], {"holder": owner, "count": 1})
        self.assertEqual(details["PR 2"], {"request": 2, "review": "0002", "recommendation": "merge",
                                           "required": [], "author": "none", "disputed": []})

    def test_status_json_matches_documented_fields(self):
        # Make both detail variants, both Carry objects, a live handover and
        # unrestricted start lines appear in the installed command's output.
        ptt = self.records / "bin/ptt"
        designer = self.session_env("designer-session")
        integrator = self.session_env("integrator-session")
        run(ptt, "nudges", "off")
        holder = run(ptt, "take", "designer", env=designer).stdout.strip()
        run(ptt, "take", "integrator", env=integrator)
        run(ptt, "free", "integrator", "--as", "user", "--reason", "fixture")
        self.cited_run(files=["build/a.o"], builds="build")
        self.request("open", "000002", "pending", self.base,
                     dict(kind="review", author="reviewer", recommendation="merge"))
        notes = self.records / "handoff/notes"
        notes.mkdir(parents=True, exist_ok=True)
        message(notes / "unread.md", to="designer", **{"from": "user"})
        self.records_commit()
        run(ptt, "handover", holder, env=designer)

        # Each table row describes the complete set of keys of one object.
        # A repeated path describes alternatives such as review and cleanup.
        documented = set()
        parameters = (HERE / "parameters.md").read_text()
        table = parameters.split("| JSON object | Fields | Meaning |\n", 1)[1].split("\n\n", 1)[0]
        for line in table.splitlines()[1:]:
            path, fields = line.split("|")[1:3]
            keys = tuple(sorted(re.findall(r"`([^`]+)`", fields)))
            documented.add((path.strip().strip("`"), keys))

        observed = set()

        def visit(value, path):
            if isinstance(value, dict):
                observed.add((path or "status", tuple(sorted(value))))
                for key, child in value.items():
                    visit(child, f"{path}.{key}" if path else key)
            elif isinstance(value, list):
                for child in value:
                    visit(child, path + "[]")

        for options in ((), ("--cleanup",)):
            output = run(ptt, "status", "--json", *options, cwd=self.root).stdout
            visit(json.loads(output), "")
        self.assertSetEqual(documented, observed)

    def test_status_header_index_tracks_changes_and_recovers(self):
        first = self.make_run("first", "me", "topic", self.base)
        source = load_tool(self.records / "bin", "test-run")
        headers = source["owned_headers"]
        with patch.dict(headers.__globals__, run_header=Mock(wraps=source["run_header"])):
            parse = headers.__globals__["run_header"]

            def check(expected, reads):
                parse.reset_mock()
                self.assertEqual({p.name: h["by"] for p, h in headers(indexed=True).items()}, expected)
                self.assertCountEqual([call.args[0].name for call in parse.call_args_list], reads)

            check({"first": "me"}, ["first"])
            check({"first": "me"}, [])
            second = self.make_run("second", "you", "topic", self.base)
            check({"first": "me", "second": "you"}, ["second"])
            header = first / "run.md"
            header.write_text(header.read_text().replace("by: me", "by: us"))
            shutil.rmtree(second)
            check({"first": "us"}, ["first"])
            index = self.runs / ".partitur-run-headers-v1"
            index.write_bytes(index.read_bytes().replace(b'"us"', b'"xx"'))
            check({"first": "us"}, ["first"])
            index.unlink()
            check({"first": "us"}, ["first"])
            header.unlink()
            header.symlink_to("run.md")
            index.write_bytes(b"broken")
            check({}, [])
            self.assertEqual(source["read_header_index"](index), {})

    def test_status_tracks_cleanup_by_creator_until_the_candidates_are_gone(self):
        owner = "worker-T0001"
        self.task("done", "finished", ["release", "take", "done", "close"])
        head = self.branch_commit("finished")
        self.request("merged", "000001", "finished", head)
        whole = self.make_run("20260101T000000Z-aaaaaaa", owner, "finished", head)
        cited = self.make_run("20260101T000001Z-bbbbbbb", owner, "finished", head,
                              builds="objects", files=["objects/a", "keep"])
        other = self.make_run("20260101T000002Z-ccccccc", "designer-g1", "finished", head)
        self.make_run("20260101T000003Z-ddddddd", "unknown", "finished", head)
        inferred = self.make_run("20260101T000004Z-eeeeeee", owner, "finished", head,
                                 files=["build/log"])
        log_only = self.make_run("20260101T000005Z-ffffff0", owner, "finished", head)
        git(self.code, "commit", "-q", "--allow-empty", "-m", f"Evidence: {log_only.name}")
        records_only = self.make_run("20260101T000006Z-ffffff1", owner, "finished", head)
        legacy = self.make_run("named-run", owner, "finished", head)
        prefix = self.make_run("20260101T000007Z-2026010", owner, "finished", head)
        overlap = self.make_run("20260101T000008Z-abcdef0", owner, "finished", head)
        (self.records / "evidence.md").write_text(f"{cited.name} and {inferred.name} and {legacy.name}")
        (self.records / "legacy.txt").write_bytes(
            b"\xff " + (prefix.name + overlap.name[7:]).encode("ascii"))
        self.records_commit(f"Evidence: {records_only.name}")

        def status(*args):
            return run("python3", str(self.records / "bin/ptt"), "status", "--cleanup", *args).stdout

        def cleanup_rows():
            return [row for row in json.loads(status("--json"))["rows"]
                    if "count" in (row["detail"] or {})]

        rows = cleanup_rows()
        self.assertEqual({r["detail"]["holder"] for r in rows}, {owner, "designer-g1"})
        row = next(r for r in rows if r["detail"]["holder"] == owner)
        self.assertEqual(row["actor"], "user")
        self.assertIn("2 run records to clean up", row["item"])
        self.assertEqual(row["step"], "waits on the user's decision")
        self.assertEqual(row["detail"], {"holder": owner, "count": 2})
        self.assertIn(row["item"], status())
        tool = load_tool(self.records / "bin", "test-run")
        with patch("os.scandir", wraps=os.scandir) as scan:
            self.assertEqual(tool["cleanup_by_holder"](), {owner: 2, "designer-g1": 1})
        self.assertFalse(any(self.runs in Path(c.args[0]).parents for c in scan.call_args_list))
        shutil.rmtree(whole)
        shutil.rmtree(cited / "objects")
        remaining, = cleanup_rows()
        self.assertEqual(remaining["detail"]["holder"], "designer-g1")
        self.assertTrue((cited / "keep").exists())
        shutil.rmtree(other)
        self.assertEqual(cleanup_rows(), [])

    def test_task_heads(self):
        head = self.branch_commit("t1")
        wt = self.root / "worktrees" / "t1"
        self.task("open", "t1", ["release", "take"], "Results: `worktrees/t1`.\n")
        r = self.make_run("20260101T000000Z-aaaaaaa", "me", "t1", head, checkout=wt)
        self.records_commit()
        out = self.gc("--as", "me").stdout
        self.assertIn("T0001 (held)", out)
        self.assertIn("commands: none", out)
        shutil.move(self.records / "tasks" / "open" / "T0001-t1",
                    self.records / "tasks" / "done" / "T0001-t1")
        message(self.records / "tasks" / "done" / "T0001-t1" / "0003-close.md",
                by="designer-g1", event="close")
        self.records_commit()
        out = self.gc("--as", "me").stdout
        self.assertIn("T0001 (closed)", out)
        self.assertEqual(self.commands(out), [f"rm -rf -- {r}"])
        # A worktree named by no task but still present keeps its runs.
        other = self.root / "worktrees" / "t2"
        git(self.code, "worktree", "add", "-q", "-b", "t2", str(other))
        r2 = self.make_run("20260101T000001Z-bbbbbbb", "me", "t2", head, checkout=other)
        out = self.gc("--as", "me").stdout
        self.assertNotIn(str(r2), "\n".join(self.commands(out)))
        self.assertIn(f"worktree {other}", out)

    def test_declared_and_inferred_build_directories(self):
        run_dir = self.cited_run(
            files=("out-a/result.txt", "declared-build/result.txt",
                   "build-x/result.csv", "build-x/notes.txt",
                   "build-x/other.txt", "build-x/tiny.txt"),
            builds=("out-a", "declared-build"),
        )
        run_dir.joinpath("build-x/result.csv").write_text("x" * 8000)
        run_dir.joinpath("build-x/notes.txt").write_text("x" * 7000)
        run_dir.joinpath("build-x/other.txt").write_text("x" * 6000)
        run_dir.joinpath("build-x/tiny.txt").write_text("x")
        before = sorted(p for p in self.root.rglob("*"))

        out = self.gc("--as", "me").stdout

        self.assertEqual(sorted(p for p in self.root.rglob("*")), before, "gc removed something")
        declared = out.split("\ndeclared build directories:", 1)[1].split(
            "\ninferred build directories:", 1)[0]
        inferred = out.split("\ninferred build directories:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertIn("out-a", declared)
        self.assertIn("declared-build", declared)
        self.assertIn("build-x", inferred)
        self.assertIn("name", inferred)
        for name in ("result.csv (7.8K)", "notes.txt (6.8K)", "other.txt (5.9K)"):
            self.assertIn(name, inferred)
        self.assertNotIn("tiny.txt", inferred)
        self.assertLess(out.index("declared build directories ("),
                        out.index("inferred build directories ("))
        cmds = self.commands(out)
        self.assertIn(f"rm -rf -- {run_dir / 'out-a'}", cmds)
        self.assertIn(f"rm -rf -- {run_dir / 'build-x'}", cmds)

    def test_declared_build_wins_over_inferred_rule(self):
        run_dir = self.cited_run(
            files=("build/CMakeCache.txt", "build/nested/result.txt"),
            builds=("build",),
        )

        out = self.gc("--as", "me").stdout

        self.assertNotIn("\ninferred build directories:", out)
        self.assertIn("build: 1 declared", out)
        cmds = self.commands(out)
        self.assertEqual(cmds, [f"rm -rf -- {run_dir / 'build'}"])

    def test_inferred_ancestor_walks_around_declared_subtree(self):
        run_dir = self.cited_run(
            files=("build/evidence.csv", "build/out/result.txt"),
            builds=("build/out",),
        )

        out = self.gc("--as", "me").stdout

        self.assertIn("build: 1 declared", out)
        self.assertNotIn("\ninferred build directories:", out)
        self.assertEqual(self.commands(out), [f"rm -rf -- {run_dir / 'build/out'}"])

    def test_invalid_build_declarations_get_no_command(self):
        outside = self.runs / "outside"
        outside.mkdir()
        run_dir = self.cited_run(
            files=("file.txt",),
            builds=(str(outside), "../outside", "build-link", "build-link/child",
                    "missing", "file.txt", ".", "bad\0path"),
        )
        (run_dir / "build-link").symlink_to(outside, target_is_directory=True)

        out = self.gc("--as", "me").stdout

        invalid = out.split("\ninvalid build declarations:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertIn("absolute path", invalid)
        self.assertIn("leaves the run record", invalid)
        self.assertIn("path contains a symbolic link", invalid)
        self.assertIn("does not exist", invalid)
        self.assertIn("not a directory", invalid)
        self.assertIn("must be below the run record", invalid)
        self.assertIn("path contains a null byte", invalid)
        self.assertIn("commands: none", out)

    def test_malformed_build_list_item_is_reported_once(self):
        run_dir = self.cited_run(builds="[]")
        header = run_dir / "run.md"
        header.write_text(header.read_text().replace(
            "builds: []\n", "builds:\n  broken-item\n"))

        out = self.gc("--as", "me").stdout

        invalid = out.split("\ninvalid build declarations:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertEqual(invalid.count("broken-item"), 1)
        self.assertIn("expected a '- path' list item", invalid)
        self.assertIn("nothing (1 invalid declaration)", out)
        self.assertIn("commands: none", out)

    def test_builds_scalar_is_declared(self):
        run_dir = self.cited_run(
            files=("out-a/result.txt",),
            builds="out-a",
        )

        out = self.gc("--as", "me").stdout

        declared = out.split("\ndeclared build directories:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertIn("out-a", declared)
        self.assertNotIn("invalid build declarations:", out)
        self.assertEqual(self.commands(out), [f"rm -rf -- {run_dir / 'out-a'}"])

    def test_builds_flow_list_is_rejected_with_reason(self):
        self.cited_run(builds="[a, b]")

        out = self.gc("--as", "me").stdout

        self.assertIn("flow lists are not supported; use one path or a block list", out)
        self.assertIn("nothing (1 invalid declaration)", out)
        invalid = out.split("\ninvalid build declarations:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertIn("[a, b]", invalid)
        self.assertNotIn("(header)", invalid)
        self.assertIn("commands: none", out)

    def test_invalid_declarations_do_not_count_as_going(self):
        self.cited_run(builds=("missing",), by="someone")

        own = self.gc("--as", "someone").stdout
        other = self.gc("--as", "me").stdout

        self.assertIn("nothing (1 invalid declaration)", own)
        self.assertIn("nothing (not yours; 1 invalid declaration)", other)
        invalid = other.split("\ninvalid build declarations:", 1)[1].split(
            "\ncommands", 1)[0]
        invalid_line = next(line for line in invalid.splitlines()
                            if line.startswith("20260101T000000Z-aaaaaaa"))
        self.assertIn("someone", invalid_line)

    def test_other_holder_mixed_declarations(self):
        self.cited_run(files=("out-a/file",), builds=("out-a", "missing"),
                       by="someone")

        out = self.gc("--as", "me").stdout

        self.assertIn(
            "nothing (not yours; would go: build: 1 declared; "
            "1 invalid declaration)",
            out,
        )

    def test_block_item_bracket_name_is_declared(self):
        run_dir = self.cited_run(files=("[x]/file",), builds=("[x]",))

        out = self.gc("--as", "me").stdout

        declared = out.split("\ndeclared build directories:", 1)[1].split(
            "\ncommands", 1)[0]
        self.assertIn("[x]", declared)
        self.assertNotIn("invalid build declarations:", out)
        self.assertEqual(self.commands(out), [f"rm -rf -- '{run_dir / '[x]'}'"])

    def test_largest_files_break_size_ties_by_name(self):
        self.cited_run(files=("build-x/a.txt", "build-x/m.txt",
                              "build-x/w.txt", "build-x/z.txt"))

        out = self.gc("--as", "me").stdout

        inferred = out.split("\ninferred build directories:", 1)[1].split(
            "\ncommands", 1)[0]
        positions = [inferred.index(name) for name in ("a.txt", "m.txt", "w.txt")]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("z.txt", inferred)

    def test_declared_order_is_preserved(self):
        run_dir = self.cited_run(
            files=("z-last/file", "a-first/file", "m-middle/file"),
            builds=("z-last", "a-first", "m-middle"),
        )

        out = self.gc("--as", "me").stdout

        declared = out.split("\ndeclared build directories:", 1)[1].split(
            "\ncommands", 1)[0]
        positions = [declared.index(name) for name in ("z-last", "a-first", "m-middle")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(self.commands(out), [
            f"rm -rf -- {run_dir / 'z-last'}",
            f"rm -rf -- {run_dir / 'a-first'}",
            f"rm -rf -- {run_dir / 'm-middle'}",
        ])

    def test_declared_duplicates_and_children_are_pruned(self):
        run_dir = self.cited_run(
            files=("tree/child/file", "z/file"),
            builds=("tree/child", "z", "tree", "tree", "./z"),
        )

        out = self.gc("--as", "me").stdout

        self.assertIn("build: 2 declared", out)
        self.assertEqual(self.commands(out), [
            f"rm -rf -- {run_dir / 'z'}",
            f"rm -rf -- {run_dir / 'tree'}",
        ])

    def test_other_holders_run_does_not_change_target_size(self):
        run_dir = self.cited_run(files=("out/file",), builds="out")
        before = self.gc("--as", "me").stdout
        other = self.make_run("20251231T000000Z-0000000", "someone", "feat", self.base)
        os.link(run_dir / "out/file", other / "shared-file")

        after = self.gc("--as", "me").stdout

        def declared_table(out):
            return out.split("\ndeclared build directories:", 1)[1].split(
                "\ncommands", 1)[0]

        self.assertEqual(declared_table(after), declared_table(before))

    def test_symlinked_run_name_uses_resolved_walk_path(self):
        run_dir = self.cited_run(
            files=("build/evidence.csv", "build/out/result.txt"),
            builds=("build/out",),
        )
        real = self.root / "real-runs" / run_dir.name
        real.parent.mkdir()
        shutil.move(run_dir, real)
        run_dir.symlink_to(real, target_is_directory=True)
        empty = self.root / "empty-runs"
        empty.mkdir()

        out = self.gc("--as", "me", "--root", str(empty), str(run_dir)).stdout

        self.assertIn("build: 1 declared", out)
        self.assertNotIn("\ninferred build directories:", out)
        self.assertEqual(self.commands(out), [f"rm -rf -- {run_dir / 'build/out'}"])

    def test_task_heads_by_worktree_slug(self):
        """T0010 amendment 0006: worktrees/<slug> is the task with that slug,
        found after the worktree is removed."""
        head = self.branch_commit("dev")
        self.task("open", "alpha", ["release", "take"])
        d = self.records / "tasks" / "done" / "T0002-beta"
        d.mkdir(parents=True)
        message(d / "charter.md", task="T0002", kind="worker")
        for n, kind in enumerate(["release", "take", "done", "close"], 1):
            message(d / f"{n:04d}-{kind}.md", by="worker-T0002", event=kind)
        self.records_commit()
        open_run = self.make_run("20260101T000000Z-aaaaaaa", "me", "dev", head,
                                 checkout=self.root / "worktrees" / "alpha")
        closed_run = self.make_run("20260101T000001Z-bbbbbbb", "me", "dev2", head,
                                   checkout=self.root / "worktrees" / "beta")
        out = self.gc("--as", "me").stdout
        self.assertRegex(out, open_run.name + r".*T0001 \(held\)\s+open")
        self.assertRegex(out, closed_run.name + r".*T0002 \(closed\)\s+concluded")
        self.assertEqual(self.commands(out), [f"rm -rf -- {closed_run}"])

    def test_commands_static_quoted_and_exact(self):
        head = self.branch_commit("feat")
        self.request("closed", "000001", "feat", head,
                     dict(kind="decision", author="user", head=head, decision="reject",
                          date="2026-01-01"))
        self.runs.rmdir()
        self.runs = self.root / "test runs"
        self.runs.mkdir()
        keep = self.make_run("20260101T000000Z-bbbbbbb", "me", "master", self.base)
        r = self.make_run("20260101T000001Z-aaaaaaa", "me", "feat", head, files=("a b.txt",))
        scratch = self.root / "scratch pad"
        (scratch / "dir $x").mkdir(parents=True)
        (scratch / "f;1").write_text("y")
        out = self.gc("--as", "me", "--root", str(self.runs), "--scratch", str(scratch)).stdout
        cmds = self.commands(out)
        self.assertIn("run records, named paths, and scratchpad (", out)
        self.assertEqual(cmds, [f"rm -rf -- '{r}'", f"rm -rf -- '{scratch / 'dir $x'}'",
                                f"rm -- '{scratch / 'f;1'}'"])
        for c in cmds:
            self.assertNotRegex(c.replace(str(self.root), ""), r"[*?]|\$\(|`")
        for c in cmds:
            run("sh", "-c", c)
        self.assertFalse(r.exists())
        self.assertTrue(keep.exists())
        self.assertEqual(list(scratch.iterdir()), [])


class InstallProjectCase(unittest.TestCase):
    """A temporary project and home for testing the installer."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.home = Path(tempfile.mkdtemp())
        self.env = dict(os.environ, HOME=str(self.home))
        for key in ("PTT_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                    "CODEX_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID", "XDG_DATA_HOME"):
            self.env.pop(key, None)
        code = self.root / "code"
        code.mkdir()
        git(code, "init", "-q", "-b", "master")

    def tearDown(self):
        shutil.rmtree(self.root)
        shutil.rmtree(self.home)

    def install(self, *extra, tool="all", check=True, cwd=None):
        where = [] if cwd else [str(self.root)]
        return run("python3", str(INSTALL), "--tool", tool, "--scope", "project",
                   *where, *extra, check=check, env=self.env, cwd=cwd)

    def partitur_clone(self, name="partitur"):
        """A committed copy of Partitur, to install from and then change."""
        clone = self.home / name
        shutil.copytree(HERE, clone, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__"))
        for args in (["init", "-q", "-b", "master"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@x", "commit", "-qm", "v1"]):
            git(clone, *args)
        return clone

    def commit_clone(self, clone, message):
        git(clone, "add", "-A")
        git(clone, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-qm", message)

    def install_from(self, clone, *extra, check=True, tool="claude"):
        return run("python3", str(clone / "bin" / "install"), "--tool", tool, "--scope",
                   "project", str(self.root), *extra, check=check, env=self.env)


class InstalledTools(InstallProjectCase):
    """Installed ptt and pr commands and their prompt hook entry points."""

    def test_creates_layout(self):
        out = self.install("--name", "Demo", "--records", "ws", "--repo", "code:code:master").stdout
        ws = self.root / "ws"
        self.assertEqual(git(ws, "branch", "--show-current"), "master")
        rules = (ws / "PROJECT-RULES.md").read_text()
        self.assertIn("Demo Project Instructions", rules)
        release_rule = re.search(r"(?m)^\| D21 \| (.+?) \| Proposed \|$",
                                 (HERE / "rules.md").read_text())
        self.assertIsNotNone(release_rule)
        self.assertNotIn("D21", rules)
        for name in ("ptt-done", "ptt-leave"):
            skill_text = (ws / "skills" / name / "SKILL.md").read_text()
            self.assertIn(release_rule[1], " ".join(skill_text.split()), name)
        self.assertNotIn("{{", rules)
        self.assertEqual((ws / "pr" / "repos").read_text().splitlines()[-1], "code code master")
        readme = (ws / "pr" / "README.md").read_text()
        self.assertIn("written once", readme)
        self.assertNotIn("{{", readme)
        self.assertIn("Open concerns", (ws / "handoff" / "integrator.md").read_text())
        root = ws / "tasks" / "open" / "T0000-design"
        self.assertIn("Design of Demo", (root / "charter.md").read_text())
        self.assertIn("Status of task T0000", (root / "status.md").read_text())
        ptt = [sys.executable, str(ws / "bin" / "ptt")]
        self.assertIn("T0000", run(*ptt, "tasks").stdout)
        self.assertEqual(run(*ptt, "take", "designer").stdout.strip(), "designer-g1")
        self.assertIn("Status of task T0000", (root / "status.md").read_text())
        skill = (ws / "skills" / "ptt-pr-submit" / "SKILL.md").read_text()
        self.assertNotIn("<records>", skill)
        self.assertIn("ws/pr/", skill)
        for entry, tool_dir in (("CLAUDE.md", ".claude"), ("AGENTS.md", ".agents")):
            self.assertEqual((self.root / entry).read_text(), rules)
            skills = self.root / tool_dir / "skills"
            self.assertTrue((skills / "partitur" / "SKILL.md").is_file())
            self.assertTrue((skills / "ptt-pr-review" / "SKILL.md").is_file())
        self.assertNotIn("differs", out)
        report = (self.root / "partitur-install-report.md").read_text()
        self.assertIn("fill in `ws/tasks/open/T0000-design/charter.md`", report)
        self.assertIn("it takes no role", report)
        self.assertIn("`/ptt-take designer`", report)
        self.assertIn("`$ptt-take designer`", report)
        self.assertIn('ptt record -m "install Partitur" ws', report)
        self.assertNotIn("partitur-install-report", git(ws, "status", "--porcelain"))
        listing = run("python3", str(ws / "bin" / "pr"), "list").stdout
        self.assertIn("no open requests", listing)
        self.assertEqual(sorted(p.name for p in (ws / "bin" / "lib").iterdir()),
                         sorted(p.name for p in (PROJECT_BIN / "lib").glob("*.py")))
        self.assertEqual(list(self.root.rglob("__pycache__")), [])

    def test_prompt_hook_merged_kept_and_removed(self):
        settings = self.root / ".claude" / "settings.json"
        settings.parent.mkdir()
        mine = {"type": "command", "command": "echo mine"}
        settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]},
                                        "hooks": {"UserPromptSubmit": [{"hooks": [mine]}]}}))
        clone = self.partitur_clone()
        out = self.install_from(clone).stdout
        self.assertRegex(out, r"merged\s+\.claude/settings\.json")
        data = json.loads(settings.read_text())
        self.assertEqual(data["permissions"], {"allow": ["Bash(ls)"]})
        hooks = [h for e in data["hooks"]["UserPromptSubmit"] for h in e["hooks"]]
        self.assertIn(mine, hooks)
        self.assertIn('"$CLAUDE_PROJECT_DIR"/workspace/bin/ptt inbox --quiet',
                      [h["command"] for h in hooks])
        self.assertRegex(self.install_from(clone).stdout, r"kept\s+\.claude/settings\.json")
        out = self.install_from(clone, "--uninstall").stdout
        self.assertRegex(out, r"removed\s+\.claude/settings\.json")
        data = json.loads(settings.read_text())
        self.assertEqual(data["hooks"]["UserPromptSubmit"], [{"hooks": [mine]}])

    def test_prompt_hook_alone_is_removed_with_its_file(self):
        clone = self.partitur_clone()
        self.install_from(clone)
        settings = self.root / ".claude" / "settings.json"
        self.assertIn("ptt inbox --quiet", settings.read_text())
        self.install_from(clone, "--uninstall")
        self.assertFalse(settings.exists())

    def test_codex_hook_installs_runs_and_uninstalls(self):
        moved = self.root.with_name(self.root.name + " space's $project")
        self.root.rename(moved)
        self.root = moved
        clone = self.partitur_clone()
        self.install_from(clone, "--records", "records", tool="codex")
        settings = self.root / ".codex" / "hooks.json"
        command = json.loads(settings.read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        rec = self.root / "records"
        git(rec, "config", "user.name", "t")
        git(rec, "config", "user.email", "t@x")
        ptt = ["python3", str(rec / "bin" / "ptt")]
        env = dict(self.env, CODEX_THREAD_ID="codex-A")
        holder = run(*ptt, "take", "integrator", env=env).stdout.strip()
        run(*ptt, "free", "integrator", "--as", "user", "--reason", "test", env=self.env)
        event = json.dumps(dict(hook_event_name="UserPromptSubmit", session_id="codex-A"))
        result = subprocess.run(["sh", "-c", command], input=event, cwd=self.home,
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{holder} was freed", result.stdout)
        out = self.install_from(clone, "--records", "records", tool="codex").stdout
        self.assertRegex(out, r"kept\s+\.codex/hooks\.json")
        self.assertIn("review/trust", (self.root / "partitur-install-report.md").read_text())
        self.install_from(clone, "--records", "records", "--uninstall", tool="codex")
        self.assertFalse(settings.exists())
        self.assertFalse((self.root / ".claude").exists())

    def test_update_adds_codex_hook_to_previous_install(self):
        clone = self.partitur_clone()
        ptt = clone / "project" / "bin" / "lib" / "ptt.py"
        current = ptt.read_text()
        ptt.write_text(current.replace("read_hook_session", "previous_hook_session"))
        self.commit_clone(clone, "before Codex hooks")
        self.install_from(clone, tool="all")
        settings = self.root / ".codex" / "hooks.json"
        self.assertFalse(settings.exists())
        claude = (self.root / ".claude" / "settings.json").read_bytes()
        ptt.write_text(current)
        self.commit_clone(clone, "Codex hooks")
        self.install_from(clone, "--update", tool="all")
        self.assertTrue(settings.is_file())
        self.assertEqual((self.root / ".claude" / "settings.json").read_bytes(), claude)
        self.install_from(clone, "--uninstall", tool="all")
        self.assertFalse(settings.exists())

    def test_antigravity_side_and_its_named_hook(self):
        """--tool agy: the shared entry and skills, and a named PreInvocation
        hook that runs from .agents/ and answers in JSON; other named hooks
        stay, a changed one is kept, and an empty file goes."""
        hooks = self.root / ".agents/hooks.json"
        hooks.parent.mkdir()
        hooks.write_text(json.dumps({"mine": {"Stop": [{"command": "true"}]}}))
        out = self.install(tool="agy").stdout
        self.assertIn("tools      Antigravity (--tool)", out)
        self.assertRegex(out, r"merged\s+\.agents/hooks\.json\s+\(Partitur's prompt hook\)")
        self.assertEqual(os.readlink(self.root / "AGENTS.md"), "workspace/PROJECT-RULES.md")
        self.assertFalse((self.root / "CLAUDE.md").exists())
        self.assertTrue((self.root / ".agents/skills/ptt-take/SKILL.md").is_file())
        self.assertTrue((self.root / ".agents/skills/partitur/SKILL.md").is_file())
        data = json.loads(hooks.read_text())
        self.assertEqual(data["mine"], {"Stop": [{"command": "true"}]})
        self.assertEqual(data["partitur-inbox"], {"PreInvocation": [
            {"type": "command", "command": "../workspace/bin/ptt inbox --quiet --hook"}]})
        self.assertIn("Antigravity: start `agy` once in the workspace root and trust",
                      (self.root / "partitur-install-report.md").read_text())
        event = json.dumps(dict(hookEventName="PreInvocation", conversationId="A",
                                invocationNum=0))
        answer = run("sh", "-c", data["partitur-inbox"]["PreInvocation"][0]["command"],
                     cwd=hooks.parent, env=self.env, input=event)
        self.assertEqual((answer.returncode, answer.stdout), (0, "{}\n"))
        self.assertRegex(self.install(tool="agy").stdout,
                         r"kept\s+\.agents/hooks\.json\s+\(Partitur's prompt hook\)")
        data["partitur-inbox"]["PreInvocation"][0]["timeout"] = 5
        hooks.write_text(json.dumps(data))
        out = self.install("--uninstall", tool="agy").stdout
        self.assertRegex(out, r"modified\s+\.agents/hooks\.json")
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertIn("partitur-inbox", json.loads(hooks.read_text()))
        del data["partitur-inbox"]["PreInvocation"][0]["timeout"]
        hooks.write_text(json.dumps(data))
        self.install(tool="agy")
        self.install("--uninstall", tool="agy")
        self.assertEqual(json.loads(hooks.read_text()), {"mine": {"Stop": [{"command": "true"}]}})
        self.install(tool="agy")
        hooks.write_text(json.dumps({"partitur-inbox": data["partitur-inbox"]}))
        self.install("--uninstall", tool="agy")
        self.assertFalse((self.root / ".agents").exists())


class InstallProject(InstallProjectCase):
    def test_one_tool_only(self):
        self.install(tool="codex")
        self.assertTrue((self.root / "AGENTS.md").is_symlink())
        self.assertTrue((self.root / ".agents" / "skills" / "ptt-pr-submit").is_symlink())
        self.assertFalse((self.root / "CLAUDE.md").exists())
        self.assertFalse((self.root / ".claude").exists())

    def test_both_tools_discover_only_installed_skills(self):
        self.install("--records", "partitur-records", tool="all")
        skills = self.root / ".agents" / "skills"
        expected = ["partitur", *[p.name for p in (HERE / "project/skills").iterdir()]]
        for directory in (".agents", ".claude"):
            found = skill_files(self.root / directory / "skills")
            self.assertEqual(sorted(p.parent.name for p in found), sorted(expected))
            brief = self.root / directory / "skills/ptt-brief"
            self.assertIn("disable-model-invocation: true", (brief / "SKILL.md").read_text())
            self.assertEqual((brief / "agents/openai.yaml").read_text(),
                             "policy:\n  allow_implicit_invocation: false\n")
            for path in found:
                if path.parent.name.startswith("ptt-"):
                    self.assertNotIn("<records>", path.read_text())
                    self.assertIn("partitur-records/bin/", path.read_text())
                    policy = HERE / "project/skills" / path.parent.name / "agents/openai.yaml"
                    if policy.exists():
                        self.assertEqual((path.parent / "agents/openai.yaml").read_text(),
                                         policy.read_text())
        entry = skills / "partitur"
        for directory, _, files in os.walk(entry, followlinks=True):
            for name in files:
                path = Path(directory) / name
                if path.suffix == ".md":
                    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", path.read_text()):
                        if not target.startswith(("http://", "https://")):
                            self.assertTrue((path.parent / target).exists(), (path, target))
        self.assertEqual((entry / "bin/install").resolve(), INSTALL)
        self.assertEqual(entry.resolve(), HERE)
        self.assertEqual((self.root / ".claude/skills/partitur").resolve(), HERE)
        self.assertNotIn("created", self.install("--records", "partitur-records").stdout)

    def test_rerun_keeps_and_reports(self):
        self.install()
        rules = self.root / "workspace" / "PROJECT-RULES.md"
        rules.write_text(rules.read_text() + "\nproject rule\n")
        tool = self.root / "workspace" / "bin" / "pr"
        tool.write_text(tool.read_text() + "\n# local change\n")
        out = self.install().stdout
        self.assertNotIn("created", out)
        self.assertRegex(out, r"kept\s+workspace/PROJECT-RULES\.md")
        self.assertRegex(out, r"kept\s+workspace/pr/repos")
        self.assertRegex(out, r"(differs|modified)\s+workspace/bin/pr")
        self.assertIn("project rule", rules.read_text())
        self.assertIn("# local change", tool.read_text())

    def test_repo_options(self):
        self.install()
        table = self.root / "workspace" / "pr" / "repos"
        self.assertEqual(table.read_text().splitlines()[1:], ["code code master"])
        out = self.install("--add-repo", "lib:third/lib:main").stdout
        self.assertRegex(out, r"updated\s+workspace/pr/repos")
        self.assertEqual(table.read_text().splitlines()[1:], ["code code master",
                                                              "lib third/lib main"])
        self.assertIn("repository lib: no Git checkout at third/lib", out)
        out = self.install("--repo", "only:code:master").stdout
        self.assertRegex(out, r"replaced\s+workspace/pr/repos")
        self.assertRegex(out, r"backed up\s+workspace/pr/repos")
        self.assertEqual(table.read_text().splitlines()[1:], ["only code master"])
        req = self.root / "workspace" / "pr" / "merged" / "000001-x"
        req.mkdir(parents=True)
        (req / "0001-request.md").write_text("---\nrepo: research\n---\n")
        out = self.install().stdout
        self.assertIn("requests name repository research", out)
        self.assertIn("--add-repo research:<checkout>:<main branch>", out)

    def test_rules_merge_into_existing_file(self):
        ws = self.root / "workspace"
        ws.mkdir()
        git(ws, "init", "-q", "-b", "master")
        (ws / "pr").mkdir()
        rules = ws / "PROJECT-RULES.md"
        rules.write_text("# My project\n\nOur own rules.\n\n## Domain\n\n- keep units SI\n")
        out = self.install().stdout
        self.assertRegex(out, r"not merged\s+workspace/PROJECT-RULES.md")
        self.assertIn("real conflicts", out)
        self.assertNotIn("partitur rules begin", rules.read_text())
        report = (self.root / "partitur-install-report.md").read_text()
        self.assertIn("rerun this install with --merge-rules", report)
        self.assertIn("not merged", report)                 # the output, kept
        self.assertIn("Read partitur-install-report.md", out)
        out = self.install("--merge-rules").stdout
        self.assertRegex(out, r"merged\s+workspace/PROJECT-RULES.md")
        text = rules.read_text()
        self.assertTrue(text.startswith("# My project\n\nOur own rules.\n\n<!-- partitur rules begin"))
        self.assertIn("- keep units SI", text)
        self.assertRegex(self.install().stdout, r"kept\s+workspace/PROJECT-RULES.md")

    def test_release_tag_reused_without_writing_even_git_metadata(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@x",
            "tag", "-a", "v0.1", "-m", "release")
        (seed / "README.md").write_text("another version\n")
        self.commit_clone(seed, "newer seed")
        git(seed, "branch", "v0.1")  # The tag wins over a branch with the same name.
        releases = self.home / "releases with spaces"
        args = ("--release=v0.1", "--releases-dir", str(releases), "--records", "records")
        self.install_from(seed, *args, tool="all")
        clone = releases / f"partitur-{commit[:7]}"
        self.assertEqual(git(clone, "rev-parse", "HEAD"), commit)
        self.assertEqual(git(clone, "branch", "--show-current"), "")
        self.assertEqual((self.root / ".agents/skills/partitur").resolve(), clone)
        self.assertEqual((self.root / "records/.partitur-version").read_text().splitlines(),
                         [f"partitur {commit}", f"source {clone}", "tools claude codex agy"])
        before = tree_snapshot(clone)
        self.install_from(seed, *args, "--update", tool="all")
        self.assertEqual(tree_snapshot(clone), before)

    def test_release_commit_and_default_directory(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        self.install_from(seed, "--release", commit[:12])
        clone = self.home / ".local/share/partitur/releases" / f"partitur-{commit[:7]}"
        self.assertEqual(git(clone, "rev-parse", "HEAD"), commit)
        self.assertEqual(git(clone, "branch", "--show-current"), "")
        self.assertEqual((self.root / ".claude/skills/partitur").resolve(), clone)
        before = tree_snapshot(clone)
        run("python3", str(seed / "bin/install"), "--release", commit,
            "--scope", "user", "--tool", "codex", env=self.env)
        self.assertEqual((self.home / ".agents/skills/partitur").resolve(), clone)
        self.assertEqual(tree_snapshot(clone), before)

    def test_release_xdg_data_home(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        fallback = self.home / ".local/share/partitur/releases"
        data = self.home / "xdg data"
        for i, (value, directory) in enumerate(((None, fallback), ("", fallback),
                ("relative data", fallback), (str(data), data / "partitur/releases"))):
            with self.subTest(value=value):
                project = self.root / f"project-{i}"
                project.mkdir()
                env = dict(self.env)
                if value is not None:
                    env["XDG_DATA_HOME"] = value
                run("python3", str(seed / "bin/install"), "--release", commit,
                    "--scope", "project", str(project), "--tool", "codex",
                    cwd=project, env=env)
                clone = directory / f"partitur-{commit[:7]}"
                self.assertEqual((project / ".agents/skills/partitur").resolve(), clone)
                self.assertEqual(git(clone, "rev-parse", "HEAD"), commit)
                self.assertFalse((project / "relative data").exists())

    def test_release_directory_overrides_xdg_data_home(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        data = self.home / "xdg data"
        directory = self.home / "explicit releases"
        run("python3", str(seed / "bin/install"), "--release", commit,
            "--releases-dir", str(directory), "--scope", "project", str(self.root),
            "--tool", "codex", env=dict(self.env, XDG_DATA_HOME=str(data)))
        clone = directory / f"partitur-{commit[:7]}"
        self.assertEqual((self.root / ".agents/skills/partitur").resolve(), clone)
        self.assertFalse(data.exists())

    def test_release_missing_or_invalid_version_creates_nothing(self):
        seed = self.partitur_clone()
        git(seed, "tag", "v0.1")  # Lightweight tags are not release tags.
        git(seed, "branch", "abcd")  # A hexadecimal branch name is not a commit ID.
        releases = self.home / "no releases yet"
        for version in ("v0.999", "v0.1", "v0.0", "master", "abcd", "", "f" * 40):
            with self.subTest(version=version):
                result = self.install_from(seed, "--release", version,
                                           "--releases-dir", str(releases), check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(repr(version), result.stderr)
                self.assertFalse(releases.exists())
                self.assertFalse((self.root / "workspace").exists())

    def test_release_rejects_existing_paths_untouched(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        for kind in ("empty", "file", "symlink", "dangling", "attached", "wrong-commit",
                     "modified", "untracked", "worktree", "extra-history", "extra-ref",
                     "extra-object", "alternate"):
            with self.subTest(kind=kind):
                releases = self.home / kind
                releases.mkdir()
                clone = releases / f"partitur-{commit[:7]}"
                if kind == "empty":
                    clone.mkdir()
                elif kind == "file":
                    clone.write_text("keep this\n")
                elif kind == "symlink":
                    clone.symlink_to(seed, target_is_directory=True)
                elif kind == "dangling":
                    clone.symlink_to(self.home / "missing")
                elif kind == "worktree":
                    git(seed, "worktree", "add", "--detach", str(clone), commit)
                else:
                    git(self.home, "clone", "-q", *(["--shared"] if kind == "alternate" else []),
                        str(seed), str(clone))
                    if kind != "attached":
                        git(clone, "checkout", "-q", "--detach", commit)
                    if kind in ("wrong-commit", "modified"):
                        (clone / "README.md").write_text("changed\n")
                    if kind == "wrong-commit":
                        self.commit_clone(clone, "different version")
                    if kind == "untracked":
                        (clone / "keep.txt").write_text("keep this too\n")
                    if kind.startswith("extra-") or kind == "alternate":
                        for ref in git(clone, "for-each-ref", "--format=%(refname)").splitlines():
                            git(clone, "update-ref", "-d", ref)
                    if kind == "extra-history":
                        (clone / "README.md").write_text("another commit\n")
                        self.commit_clone(clone, "unreferenced version")
                        git(clone, "checkout", "-q", "--detach", commit)
                    if kind == "extra-ref":
                        git(clone, "branch", "unrelated")
                    if kind == "extra-object":
                        subprocess.run(["git", "-C", str(clone), "hash-object", "-w", "--stdin"],
                                       input=b"unreferenced object\n", capture_output=True, check=True)
                before = tree_snapshot(clone)
                result = self.install_from(seed, "--release", commit, "--releases-dir",
                                           str(releases), check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("existing path left untouched", result.stderr)
                self.assertEqual(tree_snapshot(clone), before)
                self.assertFalse((self.root / "workspace").exists())

    def test_release_copies_only_selected_version_and_updates_from_manifest(self):
        seed = self.partitur_clone()
        old_commit = git(seed, "rev-parse", "HEAD")
        old_readme = (seed / "README.md").read_bytes()
        git(seed, "-c", "user.name=t", "-c", "user.email=t@x",
            "tag", "-a", "v0.1", "-m", "old release")
        old_tag = git(seed, "rev-parse", "refs/tags/v0.1")
        (seed / "README.md").write_text("new version\n")
        tool = seed / "project/bin/test-run"
        tool.write_text(tool.read_text() + "\n# new version\n")
        self.commit_clone(seed, "new release")
        new_commit = git(seed, "rev-parse", "HEAD")
        for tag in ("v0.2", "recovery/unused"):
            git(seed, "-c", "user.name=t", "-c", "user.email=t@x",
                "tag", "-a", tag, "-m", tag)
        git(seed, "branch", "unused")
        blob = subprocess.run(["git", "-C", str(seed), "hash-object", "-w", "--stdin"],
                              input=b"unreachable seed object\n", capture_output=True,
                              check=True).stdout.decode().strip()
        releases = self.home / "releases"
        args = ("--releases-dir", str(releases))
        self.install_from(seed, "--release", "v0.1", *args)
        old = releases / f"partitur-{old_commit[:7]}"
        self.assertEqual((old / "README.md").read_bytes(), old_readme)
        self.assertEqual(git(old, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(git(old, "for-each-ref", "--format=%(refname)"), "refs/tags/v0.1")
        objects = git(old, "cat-file", "--batch-all-objects",
                      "--batch-check=%(objectname) %(objecttype)").splitlines()
        self.assertEqual([line for line in objects if line.endswith(" commit")],
                         [old_commit + " commit"])
        self.assertEqual([line for line in objects if line.endswith(" tag")], [old_tag + " tag"])
        for excluded in (new_commit, blob, git(seed, "rev-parse", "refs/tags/recovery/unused")):
            self.assertNotEqual(run("git", "-C", str(old), "cat-file", "-e", excluded,
                                    check=False).returncode, 0)
        before = tree_snapshot(old)
        out = self.install_from(seed, "--release", "v0.2", *args, "--update").stdout
        new = releases / f"partitur-{new_commit[:7]}"
        self.assertIn(f"Installed Partitur: {old_commit} (v0.1)", out)
        self.assertIn("# new version", (self.root / "workspace/bin/test-run").read_text())
        self.assertNotEqual(run("git", "-C", str(new), "cat-file", "-e", old_commit,
                                check=False).returncode, 0)
        self.assertEqual(git(new, "for-each-ref", "--format=%(refname)"), "refs/tags/v0.2")
        self.assertEqual(tree_snapshot(old), before)

    def test_release_can_use_a_single_version_seed_without_modifying_it(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        first_dir, second_dir = self.home / "first", self.home / "second"
        self.install_from(seed, "--release", commit, "--releases-dir", str(first_dir))
        first = first_dir / f"partitur-{commit[:7]}"
        before = tree_snapshot(first)
        run("python3", str(first / "bin/install"), "--release", commit,
            "--releases-dir", str(second_dir), "--scope", "user", "--tool", "codex", env=self.env)
        second = second_dir / f"partitur-{commit[:7]}"
        self.assertEqual((self.home / ".agents/skills/partitur").resolve(), second)
        self.assertEqual(git(second, "rev-list", "--count", "HEAD"), "1")
        self.assertFalse((second / ".git/objects/info/alternates").exists())
        self.assertEqual(tree_snapshot(first), before)

    def test_release_failed_preparation_removes_new_clone(self):
        seed = self.partitur_clone()
        (seed / "project/bin/ptt").unlink()
        self.commit_clone(seed, "not an installable version")
        commit = git(seed, "rev-parse", "HEAD")
        releases = self.home / "releases"
        result = self.install_from(seed, "--release", commit, "--releases-dir", str(releases),
                                   check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("new clone removed", result.stderr)
        self.assertEqual(list(releases.iterdir()), [])
        self.assertFalse((self.root / "workspace").exists())

    def test_release_dispatches_selected_installer_with_options_and_exit_status(self):
        seed = self.partitur_clone()
        installer = seed / "bin/install"
        current = installer.read_text()
        installer.write_text("import sys\nprint(repr(sys.argv[1:]))\nsys.exit(17)\n")
        self.commit_clone(seed, "older installer")
        commit = git(seed, "rev-parse", "HEAD")
        installer.write_text(current)
        self.commit_clone(seed, "current installer")
        result = self.install_from(seed, "--release", commit, "--releases-dir="
                                   + str(self.home / "releases"), "--name=--release",
                                   "--records=records", "--update", check=False)
        self.assertEqual(result.returncode, 17)
        self.assertEqual(result.stdout.strip(), repr(["--tool", "claude", "--scope",
                         "project", str(self.root), "--name=--release", "--records=records",
                         "--update"]))

    def test_release_options_require_scope_and_version(self):
        for args in (("--release", "v0.1"),
                     ("--scope", "project", "--releases-dir", str(self.home / "releases"))):
            result = run("python3", str(INSTALL), *args, env=self.env, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((self.home / "releases").exists())
            self.assertFalse((self.home / ".local/share/partitur/releases").exists())

    def test_release_refuses_a_project_inside_its_clone(self):
        seed = self.partitur_clone()
        commit = git(seed, "rev-parse", "HEAD")
        run("python3", str(seed / "bin/install"), "--release", commit,
            "--scope", "user", "--tool", "claude", env=self.env)
        clone = self.home / ".local/share/partitur/releases" / f"partitur-{commit[:7]}"
        before = tree_snapshot(clone)
        result = run("python3", str(seed / "bin/install"), "--release", commit,
                     "--scope", "project", str(clone), "--tool", "claude", env=self.env,
                     check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outside the release clone", result.stderr)
        self.assertEqual(tree_snapshot(clone), before)

    def bootstrap_fixture(self):
        seed = self.partitur_clone()
        installer = seed / "bin/install"
        installer.write_text(installer.read_text().replace(
            'if __name__ == "__main__":\n    main()\n',
            '''if __name__ == "__main__":
    if "--release" in sys.argv:
        print("BOOTSTRAP_SEED=" + json.dumps({
            key: subprocess.check_output(["git", "-C", str(HERE), *args],
                                         text=True).strip()
            for key, args in (("head", ["rev-parse", "HEAD"]),
                              ("shallow", ["rev-parse", "--is-shallow-repository"]),
                              ("commits", ["rev-list", "--count", "HEAD"]))
        }))
    main()
'''))
        self.commit_clone(seed, "tagged bootstrap fixture")
        commit = git(seed, "rev-parse", "HEAD")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@x",
            "tag", "-a", "v0.2", "-m", "bootstrap release")
        (seed / "bin/install").write_text("raise SystemExit(99)\n")
        self.commit_clone(seed, "default branch must not run")
        git(seed, "branch", "v0.2")
        git(seed, "branch", "v0.3")  # A branch without a release tag.
        bare = self.home / "remote.git"
        git(self.home, "clone", "-q", "--bare", str(seed), str(bare))
        config = self.home / "bootstrap.gitconfig"
        git(self.home, "config", "--file", str(config),
            f"url.{bare.as_uri()}.insteadOf", "https://github.com/QiaoLei-88/Partitur")
        staging = self.home / "bootstrap tmp"
        staging.mkdir()
        env = dict(self.env, GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1",
                   GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0", TMPDIR=str(staging))
        return commit, staging, env

    def test_bootstrap_installs_tag_offline_and_reuses_without_writes(self):
        commit, staging, env = self.bootstrap_fixture()
        releases = self.home / "releases"
        options = ["v0.2", "--scope", "project", "--tool", "codex",
                   "--releases-dir", str(releases), "--records", "records"]
        result = subprocess.run(["sh", "-s", "--", *options], cwd=self.root, env=env,
                                input=(HERE / "bin/bootstrap").read_text(),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        audit = next(line.removeprefix("BOOTSTRAP_SEED=")
                     for line in result.stdout.splitlines()
                     if line.startswith("BOOTSTRAP_SEED="))
        self.assertEqual(json.loads(audit),
                         {"head": commit, "shallow": "true", "commits": "1"})
        clone = releases / f"partitur-{commit[:7]}"
        self.assertEqual((self.root / "records/.partitur-version").read_text().splitlines(),
                         [f"partitur {commit}", f"source {clone}", "tools codex"])
        self.assertEqual((self.root / ".agents/skills/partitur").resolve(), clone)
        self.assertEqual(git(clone, "rev-parse", "HEAD"), commit)
        self.assertEqual(git(clone, "branch", "--show-current"), "")
        self.assertEqual(list(staging.iterdir()), [])
        self.assertFalse((clone / ".git/objects/info/alternates").exists())
        git(clone, "fsck", "--full")  # Objects remain available after the seed is removed.
        before = tree_snapshot(clone)
        run("sh", str(HERE / "bin/bootstrap"), *options, cwd=self.root, env=env)
        self.assertEqual(list(staging.iterdir()), [])
        self.assertEqual(tree_snapshot(clone), before)

    def test_bootstrap_failure_cleans_seed_and_installs_nothing(self):
        _, staging, env = self.bootstrap_fixture()
        for options in (("v0.999", "--scope", "project"),
                        ("v0.3", "--scope", "project"),
                        ("v0.2~1", "--scope", "project"),
                        ("v0.2", "--scope", "invalid")):
            with self.subTest(options=options):
                result = run("sh", str(HERE / "bin/bootstrap"), *options, cwd=self.root,
                             env=env, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(list(staging.iterdir()), [])
                self.assertFalse((self.home / ".local/share/partitur/releases").exists())
                self.assertFalse((self.root / "workspace").exists())

    def test_bootstrap_requires_a_tag(self):
        result = run("sh", str(HERE / "bin/bootstrap"), cwd=self.root, env=self.env,
                     check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage: bootstrap TAG", result.stderr)
        self.assertFalse((self.home / ".local/share/partitur/releases").exists())

    def single_version(self, seed, name):
        clone = self.home / name
        git(self.home, "init", "-q", str(clone))
        git(clone, "fetch", "-q", "--depth=1", "--no-tags", str(seed),
            git(seed, "rev-parse", "HEAD"))
        git(clone, "checkout", "-q", "--detach", "FETCH_HEAD")
        self.assertEqual(git(clone, "rev-list", "--count", "HEAD"), "1")
        return clone

    def test_manifest_updates_and_uninstalls_without_old_clone_or_history(self):
        seed = self.partitur_clone()
        old = self.single_version(seed, "release-old")
        old_commit = git(old, "rev-parse", "HEAD")
        self.install_from(old, tool="all")
        manifest = self.root / "workspace/.partitur-manifest.json"
        state = json.loads(manifest.read_text())
        self.assertEqual(state["format"], 1)
        self.assertEqual(state["entries"]["workspace/bin/pr"]["sha"],
                         hashlib.sha256((old / "project/bin/pr").read_bytes()).hexdigest())
        self.assertEqual(state["entries"][".codex/hooks.json"]["tool"], "codex")
        modified = self.root / "workspace/bin/pr"
        modified.write_text(modified.read_text() + "\n# local change\n")
        local = modified.read_bytes()
        own = self.root / "workspace/own-note.md"
        own.write_text("project-owned\n")
        rules = self.root / "workspace/PROJECT-RULES.md"
        rules.write_text(rules.read_text() + "\nProject-owned rule.\n")
        settings = self.root / ".codex/hooks.json"
        config = json.loads(settings.read_text())
        config["custom"] = "keep"
        settings.write_text(json.dumps(config))
        for name in ("pr", "test-run"):
            (seed / "project/bin" / name).unlink()
        skill = seed / "project/skills/ptt-inbox/SKILL.md.in"
        skill.write_text(skill.read_text() + "\nNew skill instructions.\n")
        (seed / "project/bin/new-helper").write_text("#!/bin/sh\nexit 0\n")
        notes = seed / "RELEASE-NOTES.md"
        notes.write_text(notes.read_text().replace("## Unreleased\n",
                         "## Unreleased\n\n- Manifest test action.\n", 1))
        self.commit_clone(seed, "new release")
        new = self.single_version(seed, "release-new")
        shutil.rmtree(old)
        self.assertNotEqual(run("git", "-C", str(new), "cat-file", "-e", old_commit,
                                check=False).returncode, 0)
        out = self.install_from(new, "--update", tool="all").stdout
        self.assertIn("Release notes: 1 new entries.", out)
        self.assertIn("Manifest test action.", out)
        self.assertEqual(modified.read_bytes(), local)
        self.assertFalse((self.root / "workspace/bin/test-run").exists())
        self.assertTrue((self.root / "workspace/bin/new-helper").is_file())
        self.assertIn("New skill instructions.",
                      (self.root / "workspace/skills/ptt-inbox/SKILL.md").read_text())
        self.assertEqual(json.loads(settings.read_text())["custom"], "keep")
        state = json.loads(manifest.read_text())
        self.assertIn("workspace/bin/pr", state["entries"])
        self.assertNotIn("workspace/bin/test-run", state["entries"])
        backup = self.home / "backup"
        self.install_from(new, "--update", "--force", "--backup-to", str(backup), tool="all")
        self.assertFalse(modified.exists())
        self.assertEqual((backup / "workspace/bin/pr").read_bytes(), local)
        self.assertNotIn("workspace/bin/pr", json.loads(manifest.read_text())["entries"])
        shutil.rmtree(new / ".git")
        self.install_from(new, "--uninstall", tool="all")
        self.assertFalse(manifest.exists())
        self.assertFalse((self.root / "workspace/bin/new-helper").exists())
        self.assertEqual(own.read_text(), "project-owned\n")
        self.assertIn("Project-owned rule.", rules.read_text())
        self.assertEqual(json.loads(settings.read_text()), {"custom": "keep"})

    def test_manifest_migrates_legacy_baseline_once_from_stamped_clone(self):
        seed = self.partitur_clone()
        old = self.single_version(seed, "release-old")
        self.install_from(old)
        manifest = self.root / "workspace/.partitur-manifest.json"
        manifest.unlink()  # Model an installation predating manifests.
        original_hash = hashlib.sha256((old / "project/bin/pr").read_bytes()).hexdigest()
        modified = self.root / "workspace/bin/pr"
        modified.write_text(modified.read_text() + "\n# project change\n")
        local = modified.read_bytes()
        for name in ("pr", "test-run"):
            path = seed / "project/bin" / name
            path.write_text(path.read_text() + "\n# new release\n")
        self.commit_clone(seed, "new release")
        new = self.single_version(seed, "release-new")
        self.install_from(new, "--update")
        self.assertEqual(modified.read_bytes(), local)
        self.assertIn("# new release", (self.root / "workspace/bin/test-run").read_text())
        self.assertEqual(json.loads(manifest.read_text())["entries"]["workspace/bin/pr"]["sha"],
                         original_hash)
        shutil.rmtree(old)
        shutil.rmtree(new / ".git")
        out = self.install_from(new, "--update").stdout
        self.assertNotIn("original commit unavailable", out)
        self.assertEqual(modified.read_bytes(), local)
        self.assertEqual(json.loads(manifest.read_text())["entries"]["workspace/bin/pr"]["sha"],
                         original_hash)

    def test_manifest_partial_uninstall_needs_no_source_history(self):
        seed = self.partitur_clone()
        self.install_from(seed, tool="all")
        shutil.rmtree(seed / ".git")
        self.install_from(seed, "--uninstall", tool="codex")
        self.assertTrue((self.root / "workspace/bin/ptt").is_file())
        self.assertTrue((self.root / "CLAUDE.md").is_symlink())
        self.assertTrue((self.root / "AGENTS.md").is_symlink())    # Antigravity's too
        self.assertFalse((self.root / ".codex/hooks.json").exists())
        state = json.loads((self.root / "workspace/.partitur-manifest.json").read_text())
        self.assertFalse(any(e["tool"] == "codex" for e in state["entries"].values()))
        self.assertEqual(state["entries"]["AGENTS.md"]["tool"], "agy")
        self.install_from(seed, "--uninstall", tool="claude")
        self.install_from(seed, "--uninstall", tool="agy")
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertFalse((self.root / "workspace/.partitur-manifest.json").exists())
        self.assertTrue((self.root / "workspace/tasks/open/T0000-design/charter.md").is_file())

    def test_manifest_unknown_legacy_baseline_preserves_unknown_files(self):
        seed = self.partitur_clone()
        self.install_from(seed)
        manifest = self.root / "workspace/.partitur-manifest.json"
        manifest.unlink()
        stamp = self.root / "workspace/.partitur-version"
        lines = stamp.read_text().splitlines()
        lines[0] = "partitur " + "f" * 40
        stamp.write_text("\n".join(lines) + "\n")
        modified = self.root / "workspace/bin/pr"
        modified.write_text("project edit\n")
        own = self.root / "workspace/bin/own-file"
        own.write_text("keep\n")
        out = self.install_from(seed, "--update").stdout
        self.assertIn("original commit unavailable", out)
        self.assertEqual(modified.read_text(), "project edit\n")
        self.assertEqual(own.read_text(), "keep\n")
        self.assertNotIn("workspace/bin/pr", json.loads(manifest.read_text())["entries"])

    def test_manifest_invalid_data_changes_nothing(self):
        seed = self.partitur_clone()
        self.install_from(seed)
        manifest = self.root / "workspace/.partitur-manifest.json"
        original = json.loads(manifest.read_text())
        bad_entry = dict(original["entries"]["workspace/bin/pr"], sha="bad")
        cases = ["{", "null", json.dumps(dict(original, format=2)),
                 json.dumps(dict(original, commit=17)),
                 json.dumps(dict(original, release_notes="bad")),
                 json.dumps(dict(original, entries={"../outside":
                            original["entries"]["workspace/bin/pr"]})),
                 json.dumps(dict(original, entries={"workspace/bin/pr": bad_entry}))]
        for content in cases:
            with self.subTest(content=content[:50]):
                manifest.write_text(content)
                before = tree_snapshot(self.root)
                result = self.install_from(seed, "--update", check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("project left untouched", result.stderr)
                self.assertEqual(tree_snapshot(self.root), before)

    def test_update_from_skill_files(self):
        clone = self.partitur_clone()
        for path in (clone / "project/skills").glob("*/SKILL.md.in"):
            path.rename(path.with_name("SKILL.md"))
        self.commit_clone(clone, "skill files before template rename")
        self.install_from(clone, "--records", "partitur-records", tool="all")
        link = self.root / ".agents/skills/partitur"
        self.assertEqual(len(skill_files(link.parent)), 1 + 2 * N_SKILLS)
        installed = {p: p.read_bytes() for p in link.parent.glob("ptt-*/SKILL.md")}
        claude_link = os.readlink(self.root / ".claude/skills/partitur")
        claude_hook = (self.root / ".claude/settings.json").read_bytes()
        for path in (clone / "project/skills").glob("*/SKILL.md"):
            path.rename(path.with_name("SKILL.md.in"))
        self.commit_clone(clone, "explicit skill templates")
        self.install_from(clone, "--records", "partitur-records", "--update", tool="all")
        self.assertEqual(link.resolve(), clone)
        self.assertEqual(len(skill_files(link.parent)), 1 + N_SKILLS)
        self.assertEqual({p: p.read_bytes() for p in installed}, installed)
        self.assertEqual(os.readlink(self.root / ".claude/skills/partitur"), claude_link)
        self.assertEqual((self.root / ".claude/settings.json").read_bytes(), claude_hook)
        self.assertEqual(git(clone, "status", "--porcelain"), "")
        self.install_from(clone, "--records", "partitur-records", "--uninstall", tool="all")
        self.assertFalse(link.is_symlink())
        self.assertEqual(skill_files(link.parent), [])
        self.assertTrue((self.root / "partitur-records/tasks/open/T0000-design/charter.md").is_file())
        self.assertEqual(git(clone, "status", "--porcelain"), "")

    def test_codex_preserves_replaced_entry(self):
        clone = self.partitur_clone()
        self.install_from(clone, tool="codex")
        link = self.root / ".agents/skills/partitur"
        link.unlink()
        custom = self.home / "custom-skill"
        custom.mkdir()
        (custom / "SKILL.md").write_text("my skill\n")
        for symlink in (True, False):
            with self.subTest(symlink=symlink):
                if symlink:
                    link.symlink_to(custom)
                else:
                    shutil.copytree(custom, link)
                self.install_from(clone, "--update", tool="codex")
                self.install_from(clone, "--uninstall", tool="codex")
                self.assertEqual((link / "SKILL.md").read_text(), "my skill\n")
                if symlink:
                    self.assertEqual(link.resolve(), custom)
                    link.unlink()
                else:
                    shutil.rmtree(link)

    def test_update_from_designer_role_layout(self):
        """A project installed when the designer was a role (handoff/designer.md)
        updates without error and is told where that file's content goes."""
        clone = self.partitur_clone()
        templates = clone / "templates"
        (templates / "designer.md").write_text("# Designer of {{PROJECT}}\n")
        charter, status = (templates / n for n in ("root-charter.md", "root-status.md"))
        saved = charter.read_text(), status.read_text()
        charter.unlink()
        status.unlink()
        self.commit_clone(clone, "designer as a role")
        self.install_from(clone)
        ws = self.root / "workspace"
        self.assertTrue((ws / "handoff" / "designer.md").exists())
        self.assertFalse((ws / "tasks" / "open" / "T0000-design").exists())
        (templates / "designer.md").unlink()
        charter.write_text(saved[0])
        status.write_text(saved[1])
        self.commit_clone(clone, "root design task")
        for extra in ((), ("--update",)):
            out = self.install_from(clone, *extra).stdout
            self.assertRegex(out, r"superseded\s+workspace/handoff/designer.md")
            self.assertIn("T0000-design/charter.md", out)
        self.assertTrue((ws / "handoff" / "designer.md").exists())
        self.assertTrue((ws / "tasks" / "open" / "T0000-design" / "charter.md").exists())
        self.assertNotIn("superseded", self.install_from(clone).stdout)
        self.install_from(clone, "--uninstall")

    def test_update_renames_rules_file(self):
        """A project installed when the rules file was <records>/CLAUDE.md:
        a plain rerun leaves it alone, --update renames it and relinks."""
        clone = self.partitur_clone()
        templates = clone / "templates"
        for name in ("rules.md", "root-charter.md"):
            path = templates / name
            path.write_text(path.read_text().replace("PROJECT-RULES.md", "CLAUDE.md"))
        self.commit_clone(clone, "rules file named CLAUDE.md")
        self.install_from(clone, tool="all")
        ws = self.root / "workspace"
        old, new = ws / "CLAUDE.md", ws / "PROJECT-RULES.md"
        old.write_text(old.read_text() + "\nSee workspace/CLAUDE.md for the deviations.\n")
        self.assertEqual(os.readlink(self.root / "AGENTS.md"), "workspace/CLAUDE.md")
        git(clone, "checkout", "-q", "HEAD~1", "--", "templates")
        self.commit_clone(clone, "rules file named PROJECT-RULES.md")
        out = self.install_from(clone, tool="all").stdout
        self.assertRegex(out, r"outdated\s+workspace/CLAUDE.md")
        self.assertFalse(new.exists())
        self.assertEqual(os.readlink(self.root / "CLAUDE.md"), "workspace/CLAUDE.md")
        out = self.install_from(clone, "--update", tool="all").stdout
        self.assertRegex(out, r"renamed\s+workspace/CLAUDE.md")
        self.assertRegex(out, r"updated\s+workspace/PROJECT-RULES.md")
        self.assertRegex(out, r"mentions\s+workspace/PROJECT-RULES.md")
        self.assertRegex(out, r"mentions\s+workspace/tasks/open/T0000-design/charter.md")
        self.assertFalse(old.exists())
        self.assertIn("See workspace/CLAUDE.md", new.read_text())
        self.assertIn("This file, `workspace/PROJECT-RULES.md`", new.read_text())
        for entry in ("CLAUDE.md", "AGENTS.md"):
            self.assertEqual(os.readlink(self.root / entry), "workspace/PROJECT-RULES.md")
        self.assertNotIn("renamed", self.install_from(clone, tool="all").stdout)
        self.install_from(clone, "--uninstall", tool="all")
        self.assertFalse((self.root / "CLAUDE.md").is_symlink())
        self.assertNotIn("partitur rules begin", new.read_text())

    def update_one_tool_after_rename(self, tool, other, custom=False, recorded=None):
        """Install for both tools when the rules file was <records>/CLAUDE.md,
        then --update for one tool only; return the other tool's entry. The
        stamp records `recorded` (default: `tool` alone, so that the other
        tool's entry lies outside the update's plan)."""
        clone = self.partitur_clone()
        for name in ("rules.md", "root-charter.md"):
            path = clone / "templates" / name
            path.write_text(path.read_text().replace("PROJECT-RULES.md", "CLAUDE.md"))
        self.commit_clone(clone, "rules file named CLAUDE.md")
        self.install_from(clone, tool="all")
        stamp = self.root / "workspace" / ".partitur-version"
        lines = stamp.read_text().splitlines()
        self.assertEqual(lines[-1], "tools claude codex agy")
        stamp.write_text("\n".join(lines[:-1] + [f"tools {recorded or tool}"]) + "\n")
        entry = self.root / other
        if custom:
            entry.unlink()
            entry.symlink_to("notes.md")
        git(clone, "checkout", "-q", "HEAD~1", "--", "templates")
        self.commit_clone(clone, "rules file named PROJECT-RULES.md")
        out = self.install_from(clone, "--update", tool=tool).stdout
        self.assertRegex(out, r"renamed\s+workspace/CLAUDE.md")
        self.assertEqual(os.readlink(self.root / {"claude": "CLAUDE.md", "codex": "AGENTS.md"}[tool]), "workspace/PROJECT-RULES.md")
        return entry, out

    def test_update_for_codex_relinks_claude_entry(self):
        entry, out = self.update_one_tool_after_rename("codex", "CLAUDE.md")
        self.assertRegex(out, r"relinked\s+CLAUDE.md")
        self.assertEqual(os.readlink(entry), "workspace/PROJECT-RULES.md")

    def test_update_for_claude_relinks_codex_entry(self):
        entry, out = self.update_one_tool_after_rename("claude", "AGENTS.md")
        self.assertRegex(out, r"relinked\s+AGENTS.md")
        self.assertEqual(os.readlink(entry), "workspace/PROJECT-RULES.md")

    def test_update_for_one_tool_keeps_custom_entry(self):
        entry, out = self.update_one_tool_after_rename("claude", "AGENTS.md", custom=True)
        self.assertNotIn("relinked", out)
        self.assertEqual(os.readlink(entry), "notes.md")

    def test_update_for_one_tool_updates_both_recorded_sides(self):
        entry, out = self.update_one_tool_after_rename("claude", "AGENTS.md",
                                                       recorded="claude codex")
        self.assertIn("tools      Claude Code (stamp), Codex (stamp)", out)
        self.assertRegex(out, r"updated\s+AGENTS.md\s+\(was workspace/CLAUDE.md\)")
        self.assertEqual(os.readlink(entry), "workspace/PROJECT-RULES.md")

    def detect_only(self, *tools):
        """An environment where auto detection finds only these tools: a
        scratch PATH with git and python3, and the tools' home directories."""
        bin_dir = self.home / "bin"
        bin_dir.mkdir(exist_ok=True)
        for name in ("git", "python3"):
            if not (bin_dir / name).exists():
                (bin_dir / name).symlink_to(shutil.which(name))
        for tool, d in (("claude", ".claude"), ("codex", ".codex")):
            if tool in tools:
                (self.home / d).mkdir(exist_ok=True)
            elif (self.home / d).is_dir():
                shutil.rmtree(self.home / d)
        return dict(self.env, PATH=str(bin_dir))

    def auto(self, clone, *extra, env, tool=None, check=True):
        return run(str(self.home / "bin" / "python3"), str(clone / "bin" / "install"),
                   *(["--tool", tool] if tool else []), "--scope", "project",
                   str(self.root), *extra, env=env, check=check)

    def sides(self):
        """The tool sides' entries present in the project."""
        paths = ("CLAUDE.md", ".claude/skills/partitur", ".claude/skills/ptt-take",
                 ".claude/settings.json", "AGENTS.md", ".agents/skills/partitur",
                 ".agents/skills/ptt-take", ".codex/hooks.json", ".agents/hooks.json")
        return {p for p in paths if (self.root / p).is_symlink() or (self.root / p).exists()}

    CLAUDE_SIDE = {"CLAUDE.md", ".claude/skills/partitur", ".claude/skills/ptt-take",
                   ".claude/settings.json"}
    CODEX_SIDE = {"AGENTS.md", ".agents/skills/partitur", ".agents/skills/ptt-take",
                  ".codex/hooks.json"}
    AGY_SIDE = {"AGENTS.md", ".agents/skills/partitur", ".agents/skills/ptt-take",
                ".agents/hooks.json"}

    def check_both_sides_where_only_claude(self, old_stamp):
        """A project installed for both tools, then updated and uninstalled
        where only Claude Code is detected."""
        clone = self.partitur_clone()
        self.install_from(clone, tool="all")
        stamp = self.root / "workspace" / ".partitur-version"
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude codex agy")
        (clone / "project/skills/ptt-take/SKILL.md.in").write_text("changed\n")
        self.commit_clone(clone, "v2")
        if old_stamp:
            stamp.write_text("\n".join(stamp.read_text().splitlines()[:2]) + "\n")
        env = self.detect_only("claude")
        out = self.auto(clone, env=env).stdout
        origin = "project" if old_stamp else "stamp"
        self.assertIn(f"tools      Claude Code ({origin}), Codex ({origin}), "
                      f"Antigravity ({origin})", out)
        self.assertNotIn("detected", out)
        self.assertRegex(out, r"outdated\s+workspace/skills/ptt-take/SKILL.md")
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude codex agy")
        out = self.auto(clone, "--update", env=env).stdout
        self.assertRegex(out, r"updated\s+workspace/skills/ptt-take/SKILL.md")
        self.assertEqual(self.sides(), self.CLAUDE_SIDE | self.CODEX_SIDE | self.AGY_SIDE)
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude codex agy")
        self.assertIn(git(clone, "rev-parse", "HEAD"), stamp.read_text())
        self.assertIn("tools      Claude Code (stamp), Codex (stamp), Antigravity (stamp)",
                      (self.root / "partitur-install-report.md").read_text())
        self.auto(clone, "--uninstall", env=env)
        self.assertEqual(self.sides(), set())
        self.assertFalse(stamp.exists())

    def test_both_sides_kept_where_only_claude_detected(self):
        self.check_both_sides_where_only_claude(old_stamp=False)

    def test_both_sides_kept_where_only_claude_detected_with_old_stamp(self):
        self.check_both_sides_where_only_claude(old_stamp=True)

    def test_old_stamp_records_present_sides_only(self):
        clone = self.partitur_clone()
        self.install_from(clone, tool="codex")
        stamp = self.root / "workspace" / ".partitur-version"
        stamp.write_text(f"partitur {git(clone, 'rev-parse', 'HEAD')}\n")
        out = self.auto(clone, env=self.detect_only("claude", "codex")).stdout
        self.assertIn("tools      Codex (project)\n", out)
        self.assertEqual(self.sides(), self.CODEX_SIDE)
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools codex")

    def test_update_adds_side_with_tool(self):
        clone = self.partitur_clone()
        self.install_from(clone, tool="claude")
        stamp = self.root / "workspace" / ".partitur-version"
        env = self.detect_only("claude")
        out = self.auto(clone, "--update", env=env, tool="codex").stdout
        self.assertIn("tools      Claude Code (stamp), Codex (--tool)", out)
        self.assertEqual(self.sides(), self.CLAUDE_SIDE | self.CODEX_SIDE)
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude codex")
        out = self.auto(clone, env=env).stdout
        self.assertIn("tools      Claude Code (stamp), Codex (stamp)", out)

    def test_install_adds_side_and_records_it_while_pending(self):
        """A plain install that adds a side records it even when it keeps
        the installing commit for a later --update."""
        clone = self.partitur_clone()
        self.install_from(clone, tool="claude")
        stamp = self.root / "workspace" / ".partitur-version"
        first = stamp.read_text().splitlines()[0]
        (clone / "project/skills/ptt-take/SKILL.md.in").write_text("changed\n")
        self.commit_clone(clone, "v2")
        out = self.install_from(clone, tool="codex").stdout
        self.assertRegex(out, r"outdated\s+workspace/skills/ptt-take/SKILL.md")
        self.assertEqual(stamp.read_text().splitlines()[0], first)
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude codex")

    def test_uninstall_one_side(self):
        clone = self.partitur_clone()
        self.install_from(clone, tool="all")
        stamp = self.root / "workspace" / ".partitur-version"
        env = self.detect_only("claude")
        out = self.auto(clone, "--uninstall", env=env, tool="codex").stdout
        self.assertIn("tools      Codex (--tool)", out)
        # Antigravity keeps the rules entry and workspace skills it shares with Codex.
        self.assertEqual(self.sides(), self.CLAUDE_SIDE | self.AGY_SIDE)
        self.assertRegex(out, r"kept\s+AGENTS.md\s+\(Antigravity uses it too\)")
        self.assertTrue((self.root / "workspace/bin/ptt").is_file())
        self.assertTrue((self.root / "workspace/skills/ptt-take/SKILL.md").is_file())
        self.assertIn("partitur rules begin",
                      (self.root / "workspace/PROJECT-RULES.md").read_text())
        self.assertRegex(out, r"updated\s+workspace/.partitur-version\s+\(tools claude agy\)")
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude agy")
        self.assertIn('-m "uninstall Partitur for Codex"', out)
        out = self.auto(clone, env=env).stdout
        self.assertIn("tools      Claude Code (stamp), Antigravity (stamp)\n", out)
        self.assertEqual(self.sides(), self.CLAUDE_SIDE | self.AGY_SIDE)
        self.auto(clone, "--uninstall", env=env, tool="claude")
        self.assertEqual(self.sides(), self.AGY_SIDE)
        self.auto(clone, "--uninstall", env=env, tool="agy")
        self.assertEqual(self.sides(), set())
        self.assertFalse(stamp.exists())
        self.assertFalse((self.root / "workspace/bin/ptt").exists())

    def test_first_install_detects(self):
        clone = self.partitur_clone()
        out = self.auto(clone, env=self.detect_only("claude")).stdout
        self.assertIn("detected Claude Code", out)
        self.assertIn("tools      Claude Code (detected)", out)
        self.assertEqual(self.sides(), self.CLAUDE_SIDE)
        stamp = (self.root / "workspace" / ".partitur-version").read_text().splitlines()
        self.assertEqual(stamp, [f"partitur {git(clone, 'rev-parse', 'HEAD')}",
                                 f"source {clone}", "tools claude"])

    def two_releases(self, old_stamp=False):
        """Install from release A, then make release B: a clone at the same commit."""
        a = self.partitur_clone("release-a")
        b = self.home / "release-b"
        git(self.home, "clone", "-q", str(a), str(b))
        git(b, "checkout", "-q", "--detach")
        self.install_from(a)
        stamp = self.root / "workspace" / ".partitur-version"
        self.assertEqual(stamp.read_text().splitlines()[1], f"source {a}")
        if old_stamp:
            stamp.write_text(f"partitur {git(a, 'rev-parse', 'HEAD')}\n")
            (self.root / "workspace/.partitur-manifest.json").unlink()  # Predates manifests too.
        return a, b, self.root / ".claude/skills/partitur"

    def check_relinks_from_another_release(self, old_stamp):
        a, b, link = self.two_releases(old_stamp)
        out = self.install_from(b).stdout
        self.assertRegex(out, r"outdated\s+\.claude/skills/partitur\s+\(--update")
        self.assertEqual(os.readlink(link), str(a))
        out = self.install_from(b, "--update").stdout
        self.assertRegex(out, rf"updated\s+\.claude/skills/partitur\s+\(was {a}\)")
        self.assertEqual(os.readlink(link), str(b))
        self.assertIn(f"source {b}", (self.root / "workspace/.partitur-version").read_text())
        self.assertRegex(self.install_from(b).stdout, r"kept\s+\.claude/skills/partitur")

    def test_update_from_another_release_relinks(self):
        self.check_relinks_from_another_release(old_stamp=False)

    def test_update_from_another_release_relinks_with_old_stamp(self):
        self.check_relinks_from_another_release(old_stamp=True)

    def check_leaves_other_links_alone(self, old_stamp):
        a, b, link = self.two_releases(old_stamp)
        other = self.home / "other"
        other.mkdir()
        elsewhere = self.partitur_clone("elsewhere")
        (elsewhere / "README.md").write_text("changed\n")
        self.commit_clone(elsewhere, "another commit")
        for target in (other, elsewhere):
            link.unlink()
            link.symlink_to(target)
            out = self.install_from(b, "--update").stdout
            self.assertRegex(out, r"differs\s+\.claude/skills/partitur\s+\(not Partitur")
            self.assertEqual(os.readlink(link), str(target))

    def test_update_leaves_other_links_alone(self):
        self.check_leaves_other_links_alone(old_stamp=False)

    def test_update_leaves_other_links_alone_with_old_stamp(self):
        self.check_leaves_other_links_alone(old_stamp=True)

    def test_update_relinks_dangling_link_to_stamped_release(self):
        a, b, link = self.two_releases()
        shutil.rmtree(a)
        out = self.install_from(b, "--update").stdout
        self.assertRegex(out, rf"updated\s+\.claude/skills/partitur\s+\(was {a}\)")
        self.assertEqual(os.readlink(link), str(b))

    def test_dangling_link_with_old_stamp_left_alone(self):
        a, b, link = self.two_releases(old_stamp=True)
        shutil.rmtree(a)
        out = self.install_from(b, "--update").stdout
        self.assertRegex(out, r"differs\s+\.claude/skills/partitur\s+\(dangling")
        self.assertEqual(os.readlink(link), str(a))

    def check_uninstall_from_another_release(self, old_stamp):
        a, b, link = self.two_releases(old_stamp)
        out = self.install_from(b, "--uninstall").stdout
        self.assertRegex(out, r"removed\s+\.claude/skills/partitur")
        self.assertFalse(link.is_symlink())

    def test_uninstall_from_another_release_removes_link(self):
        self.check_uninstall_from_another_release(old_stamp=False)

    def test_uninstall_from_another_release_removes_link_with_old_stamp(self):
        self.check_uninstall_from_another_release(old_stamp=True)

    def test_user_link_makes_link_to_another_release_redundant(self):
        a, b, link = self.two_releases()
        (self.home / ".claude" / "skills").mkdir(parents=True)
        (self.home / ".claude" / "skills" / "partitur").symlink_to(b)
        self.assertRegex(self.install_from(b).stdout, r"redundant\s+\.claude/skills/partitur")
        self.assertRegex(self.install_from(b, "--update").stdout,
                         r"removed\s+\.claude/skills/partitur")
        self.assertFalse(link.is_symlink())

    def test_update_replaces_outdated_keeps_modified(self):
        clone = self.partitur_clone()
        out = self.install_from(clone).stdout
        stamp = (self.root / "workspace" / ".partitur-version").read_text()
        self.assertIn(git(clone, "rev-parse", "HEAD"), stamp)
        self.assertNotIn("uncommitted", out)
        ws = self.root / "workspace"
        mine = ws / "bin" / "test-run"
        mine.write_text(mine.read_text() + "\n# my change\n")
        rules = ws / "PROJECT-RULES.md"
        rules.write_text(rules.read_text() + "\nproject rule\n")
        for name in ("pr", "test-run"):
            f = clone / "project" / "bin" / name
            f.write_text(f.read_text() + "\n# v2\n")
        self.commit_clone(clone, "v2")
        out = self.install_from(clone).stdout
        self.assertRegex(out, r"outdated\s+workspace/bin/pr")
        self.assertRegex(out, r"modified\s+workspace/bin/test-run")
        self.assertIn("--update", out)
        out = self.install_from(clone, "--update").stdout
        self.assertRegex(out, r"updated\s+workspace/bin/pr")
        self.assertIn("# v2", (ws / "bin" / "pr").read_text())
        self.assertIn("# my change", mine.read_text())
        self.assertIn("project rule", rules.read_text())
        self.assertIn(git(clone, "rev-parse", "HEAD"),
                      (ws / ".partitur-version").read_text())
        out = self.install_from(clone, "--update", "--force").stdout
        self.assertRegex(out, r"replaced\s+workspace/bin/test-run")
        self.assertNotIn("# my change", mine.read_text())

    def install_changelog(self, text):
        clone = self.partitur_clone()
        changes = clone / "RELEASE-NOTES.md"
        if text is None:
            changes.unlink()
        else:
            changes.write_text(text)
        self.commit_clone(clone, "old changelog")
        self.install_from(clone)
        return clone, changes

    def test_changelog_counts_then_prints_whole_new_entries(self):
        clone, changes = self.install_changelog(
            "# Changes\n\n## Unreleased\n\n- Existing entry with a\n"
            "  wrapped action.\n- Removed entry.\n\n## Earlier\n\n- Older action.\n")
        changes.write_text(
            "# Changes\n\n## Unreleased\n\n- New command.\n  Restart sessions.\n"
            "- Another new command.\n\n## Earlier\n\n"
            "- Existing entry with a wrapped action.\n- Older action.")
        self.commit_clone(clone, "new changelog only")
        ws = self.root / "workspace"

        def snapshot():
            return {p.relative_to(ws): (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in ws.rglob("*") if p.is_file()
                    and ".git" not in p.relative_to(ws).parts}

        before = snapshot()
        out = self.install_from(clone).stdout
        self.assertIn("Release notes: 2 new entries.", out)
        self.assertNotIn("- New command.", out)
        self.assertEqual(snapshot(), before)
        report = self.root / "partitur-install-report.md"
        self.assertIn("Release notes: 2 new entries.", report.read_text())
        self.assertIn("Release notes: run install with `--update`", report.read_text())
        out = self.install_from(clone, "--update").stdout
        expected = "- New command.\n  Restart sessions.\n- Another new command."
        self.assertIn(expected, out)
        self.assertIn(expected, report.read_text())
        for old in ("Existing entry", "Older action", "Removed entry"):
            self.assertNotIn(old, out)
        self.assertEqual((ws / ".partitur-version").read_text().splitlines()[0],
                         f"partitur {git(clone, 'rev-parse', 'HEAD')}")
        out = self.install_from(clone, "--update").stdout
        self.assertIn("Release notes: 0 new entries.", out)
        self.assertNotIn(expected, out)

    def test_changelog_without_old_file_gives_pointer(self):
        clone, changes = self.install_changelog(None)
        stamp = self.root / "workspace/.partitur-version"
        before = stamp.read_text()
        changes.write_text("# Changes\n\n## Unreleased\n\n- Historic change.\n")
        self.commit_clone(clone, "introduce changelog")
        for args in ((), ("--update",)):
            out = self.install_from(clone, *args).stdout
            self.assertIn("installed commit has no RELEASE-NOTES.md", out)
            self.assertIn(f"Read {changes}.", out)
            self.assertNotIn("- Historic change.", out)
            if not args:
                self.assertEqual(stamp.read_text(), before)
        self.assertIn(git(clone, "rev-parse", "HEAD"), stamp.read_text())

    def test_changelog_unknown_stamp_shows_only_unreleased(self):
        clone, changes = self.install_changelog(
            "# Changes\n\n## Unreleased\n\n- Current change.\n"
            "  Current action.\n\n## Earlier\n\n- Archived change.\n")
        stamp = self.root / "workspace/.partitur-version"
        for commit in ("f" * 40, "uncommitted"):
            with self.subTest(commit=commit):
                lines = stamp.read_text().splitlines()
                lines[0] = f"partitur {commit}"
                before = "\n".join(lines) + "\n"
                stamp.write_text(before)
                out = self.install_from(clone).stdout
                self.assertIn("1 Unreleased entries; installing commit unknown", out)
                self.assertIn(f"Installed Partitur: {commit}\n", out)
                self.assertIn("not an exact difference", out)
                self.assertNotIn("- Current change.", out)
                self.assertEqual(stamp.read_text(), before)
                out = self.install_from(clone, "--update").stdout
                self.assertIn("- Current change.\n  Current action.", out)
                self.assertNotIn("- Archived change.", out)
                self.assertIn("not an exact difference", out)
                self.assertIn(git(clone, "rev-parse", "HEAD"), stamp.read_text())

    def test_changelog_formatting_and_section_moves_are_not_new(self):
        clone, changes = self.install_changelog(
            "# Changes\n\n## Unreleased\n\n- Same words,\n  same action.\n")
        changes.write_text(
            "# Changes\n\n## Unreleased\n\n## v0.1 (2026-11-10)\n\n"
            "- Same words, same action.\n")
        self.commit_clone(clone, "move and rewrap entry")
        out = self.install_from(clone).stdout
        self.assertIn("Release notes: 0 new entries.", out)
        stamp = (self.root / "workspace/.partitur-version").read_text()
        self.assertIn(git(clone, "rev-parse", "HEAD"), stamp)

    def test_changelog_keeps_comparison_commit_when_adding_tool(self):
        clone, changes = self.install_changelog("# Changes\n\n## Unreleased\n")
        stamp = self.root / "workspace/.partitur-version"
        before = stamp.read_text().splitlines()[0]
        changes.write_text("# Changes\n\n## Unreleased\n\n- Added entry.\n")
        self.commit_clone(clone, "add entry")
        out = self.install_from(clone, tool="all").stdout
        self.assertIn("Release notes: 1 new entries.", out)
        self.assertEqual(stamp.read_text().splitlines()[0], before)
        self.assertEqual(stamp.read_text().splitlines()[-1], "tools claude codex agy")
        self.assertTrue((self.root / "AGENTS.md").is_symlink())
        self.assertIn("- Added entry.", self.install_from(clone, "--update").stdout)

    def test_changelog_first_install_and_uninstall(self):
        clone = self.partitur_clone()
        head = git(clone, "rev-parse", "HEAD")
        out = self.install_from(clone).stdout
        self.assertIn(f"Source Partitur: {head}\n", out)
        self.assertIn(f"Release notes: read {clone / 'RELEASE-NOTES.md'}", out)
        self.assertNotIn("installing commit unknown", out)
        out = self.install_from(clone, "--uninstall").stdout
        self.assertNotIn("Release notes:", out)
        self.assertIn(f"Installed Partitur: {head}\n", out)

    def test_changelog_versions_are_exact_annotated_tags(self):
        clone, notes = self.install_changelog("# Release notes\n\n## Unreleased\n")
        old = git(clone, "rev-parse", "HEAD")
        git(clone, "-c", "user.name=t", "-c", "user.email=t@x",
            "tag", "-a", "v0.1", "-m", "old release")
        notes.write_text("# Release notes\n\n## Unreleased\n\n"
                         "## v0.2 (2026-11-10)\n\n- Tagged action.\n")
        self.commit_clone(clone, "release notes for v0.2")
        head = git(clone, "rev-parse", "HEAD")
        for tag in ("v0.2", "v0.3-rc1", "maintenance"):
            git(clone, "-c", "user.name=t", "-c", "user.email=t@x",
                "tag", "-a", tag, "-m", tag)
        git(clone, "tag", "v0.99")
        git(clone, "branch", "v0.2")
        for args in ((), ("--update",)):
            out = self.install_from(clone, *args).stdout
            self.assertIn(f"Installed Partitur: {old} (v0.1)\n", out)
            self.assertIn(f"Source Partitur: {head} (v0.2)\n", out)
            self.assertIn("Release notes: 1 new entries.", out)
            report = (self.root / "partitur-install-report.md").read_text()
            self.assertIn(f"Installed Partitur: {old} (v0.1)\n", report)
            self.assertIn(f"- Partitur: {head} (v0.2)\n", report)
        self.assertIn("- Tagged action.", out)

    def test_changelog_versions_do_not_follow_ancestors_or_dirty_heads(self):
        clone, notes = self.install_changelog("# Release notes\n\n## Unreleased\n")
        old = git(clone, "rev-parse", "HEAD")
        git(clone, "-c", "user.name=t", "-c", "user.email=t@x",
            "tag", "-a", "v0.1", "-m", "old release")
        readme = clone / "README.md"
        readme.write_text(readme.read_text() + "\nNew documentation.\n")
        self.commit_clone(clone, "untagged commit after v0.1")
        head = git(clone, "rev-parse", "HEAD")
        out = self.install_from(clone, "--update").stdout
        self.assertIn(f"Installed Partitur: {old} (v0.1)\n", out)
        self.assertIn(f"Source Partitur: {head}\n", out)
        git(clone, "-c", "user.name=t", "-c", "user.email=t@x",
            "tag", "-a", "v0.2", "-m", "new release")
        notes.write_text(notes.read_text() + "\n- Uncommitted action.\n")
        out = self.install_from(clone, "--update").stdout
        self.assertIn(f"Installed Partitur: {head} (v0.2)\n", out)
        self.assertIn("Source Partitur: uncommitted\n", out)
        report = (self.root / "partitur-install-report.md").read_text()
        self.assertIn("- Partitur: uncommitted\n", report)

    def test_changelog_reads_old_commit_in_new_clone(self):
        a, b, link = self.two_releases()
        changes = b / "RELEASE-NOTES.md"
        changes.write_text(changes.read_text().replace(
            "## Unreleased\n", "## Unreleased\n\n- New release action.\n", 1))
        self.commit_clone(b, "add release action")
        shutil.rmtree(a)
        out = self.install_from(b, "--update").stdout
        self.assertIn("Release notes: 1 new entries.", out)
        self.assertIn("- New release action.", out)
        self.assertNotIn("installing commit unknown", out)
        self.assertEqual(os.readlink(link), str(b))

    def test_changelog_uncommitted_edit_is_not_stamped_as_committed(self):
        clone, changes = self.install_changelog("# Changes\n\n## Unreleased\n")
        changes.write_text("# Changes\n\n## Unreleased\n\n- Uncommitted entry.\n")
        out = self.install_from(clone, "--update").stdout
        self.assertIn("- Uncommitted entry.", out)
        self.assertIn("this Partitur has uncommitted changes", out)
        self.assertEqual((self.root / "workspace/.partitur-version").read_text().splitlines()[0],
                         "partitur uncommitted")

    def test_update_removes_what_is_no_longer_shipped(self):
        clone = self.partitur_clone()
        self.install_from(clone)
        old = self.root / "workspace" / "skills" / "ptt-whoami"
        self.assertTrue((self.root / ".claude" / "skills" / "ptt-whoami").is_symlink())
        shutil.move(clone / "project" / "skills" / "ptt-whoami",
                    clone / "project" / "skills" / "ptt-who")
        self.commit_clone(clone, "rename a skill")
        out = self.install_from(clone).stdout
        self.assertRegex(out, r"obsolete\s+workspace/skills/ptt-whoami/SKILL.md")
        self.assertRegex(out, r"created\s+workspace/skills/ptt-who/SKILL.md")
        self.assertTrue(old.exists())
        out = self.install_from(clone, "--update").stdout
        self.assertRegex(out, r"removed\s+workspace/skills/ptt-whoami/SKILL.md")
        self.assertRegex(out, r"removed\s+\.claude/skills/ptt-whoami")
        self.assertFalse(old.exists())
        self.assertFalse((self.root / ".claude" / "skills" / "ptt-whoami").is_symlink())

    def test_rules_block_update_and_forced_backup(self):
        clone = self.partitur_clone()
        self.install_from(clone)
        rules = self.root / "workspace" / "PROJECT-RULES.md"
        rules.write_text(rules.read_text().replace("(Rules specific to this project.)",
                                                   "- our domain rule"))
        t = clone / "templates" / "rules.md"
        t.write_text(t.read_text().replace("## Authorization and Scope",
                                           "## Authorization and Scope\n\n- a v2 rule"))
        tool = clone / "project" / "bin" / "pr"
        tool.write_text(tool.read_text() + "\n# v2\n")
        self.commit_clone(clone, "v2")
        mine = self.root / "workspace" / "bin" / "pr"
        mine.write_text(mine.read_text() + "\n# mine\n")
        out = self.install_from(clone).stdout
        self.assertRegex(out, r"outdated\s+workspace/PROJECT-RULES.md")
        out = self.install_from(clone, "--update").stdout
        self.assertRegex(out, r"updated\s+workspace/PROJECT-RULES.md")
        text = rules.read_text()
        self.assertIn("- a v2 rule", text)
        self.assertIn("- our domain rule", text)
        backups = self.home / "bk"
        out = self.install_from(clone, "--update", "--force", "--backup-to", str(backups)).stdout
        self.assertRegex(out, r"replaced\s+workspace/bin/pr")
        self.assertIn("# mine", (backups / "workspace" / "bin" / "pr").read_text())
        self.assertNotIn("# mine", mine.read_text())
        self.assertIn(f"Backups of replaced or removed files: {backups}", out)
        out = self.install_from(clone, "--uninstall").stdout
        self.assertRegex(out, r"removed\s+workspace/PROJECT-RULES.md")
        self.assertNotIn("partitur rules begin", rules.read_text())
        self.assertIn("- our domain rule", rules.read_text())

    def test_uninstall_keeps_records_and_changes(self):
        clone = self.partitur_clone()
        self.install_from(clone)
        ws = self.root / "workspace"
        task = ws / "tasks" / "open" / "0001-x"
        task.mkdir()
        (task / "charter.md").write_text("a task\n")
        mine = ws / "bin" / "pr"
        mine.write_text(mine.read_text() + "\n# mine\n")
        out = self.install_from(clone, "--uninstall").stdout
        self.assertRegex(out, r"removed\s+workspace/bin/ptt")
        self.assertRegex(out, r"removed\s+CLAUDE\.md")
        self.assertRegex(out, r"modified\s+workspace/bin/pr")
        self.assertFalse((ws / "bin" / "ptt").exists())
        self.assertFalse((self.root / "CLAUDE.md").is_symlink())
        self.assertFalse((self.root / ".claude").exists())
        self.assertTrue((ws / "PROJECT-RULES.md").exists())
        self.assertTrue((task / "charter.md").exists())
        self.assertTrue(mine.exists())
        self.assertFalse((ws / ".partitur-version").exists())

    def test_codex_policy_files_follow_their_skills(self):
        """agents/openai.yaml beside a skill is delivered, updated, and
        removed like the skill; one changed here is kept."""
        clone = self.partitur_clone()
        shutil.rmtree(clone / "project/skills/ptt-take/agents")
        self.commit_clone(clone, "ptt-take without a policy file")
        self.install_from(clone, tool="codex")
        ws = self.root / "workspace"
        take, done = (ws / f"skills/{s}/agents/openai.yaml" for s in ("ptt-take", "ptt-done"))
        self.assertFalse(take.exists())
        self.assertIn("allow_implicit_invocation: false", done.read_text())
        self.assertFalse((ws / "skills/ptt-whoami/agents").exists())
        git(clone, "checkout", "-q", "HEAD~1", "--", "project/skills")
        self.commit_clone(clone, "ptt-take with a policy file")
        out = self.install_from(clone, "--update", tool="codex").stdout
        self.assertRegex(out, r"created\s+workspace/skills/ptt-take/agents/openai.yaml")
        self.assertEqual((self.root / ".agents/skills/ptt-take/agents/openai.yaml").read_text(),
                         take.read_text())
        done.write_text(done.read_text() + "# mine\n")
        out = self.install_from(clone, "--uninstall", tool="codex").stdout
        self.assertRegex(out, r"modified\s+workspace/skills/ptt-done/agents/openai.yaml")
        self.assertFalse((ws / "skills/ptt-take").exists())
        self.assertIn("# mine", done.read_text())

    def test_hooks_keep_user_config_on_update_and_uninstall(self):
        clone = self.partitur_clone()
        for tool, rel in (("claude", ".claude/settings.json"), ("codex", ".codex/hooks.json")):
            with self.subTest(tool=tool):
                settings = self.root / rel
                settings.parent.mkdir(exist_ok=True)
                user = {"description": "my settings", "hooks": {"UserPromptSubmit": [
                    {"hooks": [{"type": "command", "command": "echo mine"}]}]}}
                settings.write_text(json.dumps(user))
                self.install_from(clone, tool=tool)
                installed = settings.read_text()
                data = json.loads(installed)
                data["hooks"]["UserPromptSubmit"][-1]["hooks"][0]["timeout"] = 17
                changed = json.dumps(data)
                settings.write_text(changed)
                self.assertIn("modified", self.install_from(clone, "--update", tool=tool).stdout)
                self.assertEqual(settings.read_text(), changed)
                self.assertIn("modified", self.install_from(clone, "--uninstall", tool=tool).stdout)
                self.assertEqual(settings.read_text(), changed)
                self.install_from(clone, tool=tool)
                backup = self.home / (tool + "-backup")
                self.install_from(clone, "--update", "--force", "--backup-to", str(backup), tool=tool)
                self.assertEqual((backup / rel).read_text(), changed)
                self.assertEqual(settings.read_text(), installed)
                self.install_from(clone, "--uninstall", tool=tool)
                self.assertEqual(json.loads(settings.read_text()), user)
                self.install_from(clone, tool=tool)
                settings.write_text(changed)
                backup = self.home / (tool + "-uninstall-backup")
                self.install_from(clone, "--uninstall", "--force", "--backup-to",
                                  str(backup), tool=tool)
                self.assertEqual((backup / rel).read_text(), changed)
                self.assertEqual(json.loads(settings.read_text()), user)

    def test_invalid_hook_settings_are_preserved(self):
        for tool, rel in (("claude", ".claude/settings.json"), ("codex", ".codex/hooks.json")):
            settings = self.root / rel
            settings.parent.mkdir(exist_ok=True)
            for value in ('{broken', '[]', '{"hooks": []}',
                          '{"hooks":{"UserPromptSubmit":{}}}',
                          '{"hooks":{"UserPromptSubmit":[{"hooks":[null]}]}}'):
                with self.subTest(tool=tool, value=value):
                    settings.write_text(value)
                    self.assertIn("not merged", self.install(tool=tool).stdout)
                    self.assertEqual(settings.read_text(), value)
                    self.assertIn("not merged", self.install("--uninstall", tool=tool).stdout)
                    self.assertEqual(settings.read_text(), value)

    def test_uninstall_without_stamp(self):
        r = self.install("--uninstall", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nothing to uninstall", r.stderr)

    def test_defaults_detect_checkouts(self):
        other = self.root / "lib"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        out = self.install(tool="claude", cwd=self.root).stdout
        self.assertIn("found      code (main branch master)", out)
        self.assertNotIn("warning  code", out)
        table = (self.root / "workspace" / "pr" / "repos").read_text().splitlines()
        self.assertEqual(table[1:], ["code code master", "lib lib main"])
        self.assertIn(f"{self.root.name} Project Instructions",
                      (self.root / "workspace" / "PROJECT-RULES.md").read_text())
        again = self.install(tool="claude", cwd=self.root).stdout
        self.assertNotIn("found", again)

    def test_installed_skills_match_partitur(self):
        self.install()
        for skill in [p.name for p in (HERE / "project" / "skills").iterdir()]:
            src = (HERE / "project" / "skills" / skill / "SKILL.md.in").read_text()
            got = (self.root / "workspace" / "skills" / skill / "SKILL.md").read_text()
            self.assertEqual(got, src.replace("<records>", "workspace"))
        self.assertIn("https://github.com/", (self.root / "workspace" / "PROJECT-RULES.md").read_text())
        self.assertNotIn(str(HERE), (self.root / "workspace" / "PROJECT-RULES.md").read_text())

    def test_existing_entry_file_warns(self):
        (self.root / "CLAUDE.md").write_text("old notes\n")
        out = self.install(tool="claude").stdout
        self.assertRegex(out, r"warning\s+CLAUDE\.md\ exists\ and\ is\ not\ the\ rules\ file")
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "old notes\n")

    def test_unusual_main_branch_warns(self):
        dev = self.root / "dev"
        dev.mkdir()
        git(dev, "init", "-q", "-b", "develop")
        out = self.install(tool="claude").stdout
        self.assertRegex(out, r"warning\s+dev:\ is\ develop\ its\ main\ branch\?")

    def test_refuses_code_repository_as_records(self):
        code = self.root / "code"
        (code / "f").write_text("x\n")
        git(code, "add", "f")
        git(code, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-qm", "x")
        r = self.install("--records", "code", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((code / "pr").exists())

    def test_user_scope_link_not_duplicated(self):
        (self.home / ".claude" / "skills").mkdir(parents=True)
        (self.home / ".claude" / "skills" / "partitur").symlink_to(HERE)
        out = self.install().stdout
        self.assertRegex(out, r"skipped\s+\.claude/skills/partitur")
        self.assertFalse((self.root / ".claude" / "skills" / "partitur").exists())
        self.assertTrue((self.root / ".agents" / "skills" / "partitur").is_symlink())

    def test_user_link_added_later_makes_project_link_redundant(self):
        self.install(tool="all")
        report = (self.root / "partitur-install-report.md").read_text()
        self.assertIn("--scope user --tool all", report)
        run("python3", str(INSTALL), "--scope", "user", "--tool", "all", env=self.env)
        out = self.install(tool="all").stdout
        self.assertRegex(out, r"redundant\s+\.agents/skills/partitur")
        self.assertRegex(out, r"redundant\s+\.claude/skills/partitur")
        self.assertTrue((self.root / ".agents/skills/partitur").is_symlink())
        self.assertNotIn("--scope user", (self.root / "partitur-install-report.md").read_text())
        self.assertRegex(self.install("--update", tool="all").stdout,
                         r"removed\s+\.agents/skills/partitur")
        self.assertFalse((self.root / ".agents/skills/partitur").is_symlink())
        self.assertFalse((self.root / ".claude/skills/partitur").is_symlink())
        project = skill_files(self.root / ".agents/skills")
        self.assertEqual(len(project) + 1, 1 + N_SKILLS)
        # uninstall also removes a redundant link left by an install without --update
        (self.root / ".agents/skills/partitur").symlink_to(HERE)
        self.install("--uninstall", tool="all")
        self.assertFalse((self.root / ".agents/skills/partitur").is_symlink())

    def test_codex_user_and_project_skills_do_not_overlap(self):
        run("python3", str(INSTALL), "--scope", "user", "--tool", "codex", env=self.env)
        self.install("--records", "partitur-records", tool="codex")
        project = self.root / ".agents/skills"
        user = self.home / ".agents/skills"
        found = skill_files(project) + skill_files(user)
        self.assertEqual(len(found), 1 + N_SKILLS)
        self.assertEqual(len({p.parent.name for p in found}), 1 + N_SKILLS)
        self.assertFalse((project / "partitur").exists())
        self.install("--records", "partitur-records", "--uninstall", tool="codex")
        self.assertEqual(skill_files(project), [])
        self.assertEqual(len(skill_files(user)), 1)

    def test_bad_arguments(self):
        for extra in (["--repo", "code:code"], ["--repo", "c:my code:main"],
                      ["--records", "a/b"]):
            r = self.install(*extra, check=False)
            self.assertNotEqual(r.returncode, 0, extra)
        self.assertFalse((self.root / "workspace").exists())

    def test_missing_scope_changes_nothing(self):
        r = run("python3", str(INSTALL), str(self.root), check=False, env=self.env)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--scope user", r.stdout)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["code"])

    def test_invalid_named_hooks_file_left_alone(self):
        hooks = self.root / ".agents/hooks.json"
        hooks.parent.mkdir()
        hooks.write_text("[not json")
        out = self.install(tool="agy").stdout
        self.assertRegex(out, r"not merged\s+\.agents/hooks\.json\s+\(invalid hooks file")
        self.assertEqual(hooks.read_text(), "[not json")

    def test_shared_project_link_stays_while_one_sharing_tool_lacks_a_user_link(self):
        """Codex and Antigravity read .agents/skills; the project's own
        `partitur` link is redundant only once both have user links."""
        run("python3", str(INSTALL), "--tool", "codex", "--scope", "user", env=self.env)
        out = self.install(tool="all").stdout
        link = self.root / ".agents/skills/partitur"
        self.assertTrue(link.is_symlink())
        self.assertNotIn("redundant", out)
        run("python3", str(INSTALL), "--tool", "agy", "--scope", "user", env=self.env)
        self.assertTrue((self.home / ".gemini/config/skills/partitur/SKILL.md").is_file())
        self.assertRegex(self.install().stdout, r"redundant\s+\.agents/skills/partitur")
        self.install("--update")
        self.assertFalse(link.is_symlink())
        self.assertTrue((self.root / ".agents/skills/ptt-take").is_symlink())

    def test_rules_beyond_antigravity_limit_warn(self):
        self.install(tool="claude")
        rules = self.root / "workspace/PROJECT-RULES.md"
        rules.write_text(rules.read_text() + "\n## Project Rules\n\n" + "x" * 25000 + "\n")
        self.assertNotIn("Antigravity reads only", self.install(tool="claude").stdout)
        out = self.install(tool="agy").stdout
        self.assertRegex(out, r"warning    workspace/PROJECT-RULES.md has \d+ bytes: "
                              r"Antigravity reads only the first 24000")
        self.assertIn("Warnings:", (self.root / "partitur-install-report.md").read_text())

    def test_auto_detects_tools(self):
        tools = self.home / "bin"
        tools.mkdir()
        for name in ("git", "python3"):
            (tools / name).symlink_to(shutil.which(name))
        env = dict(self.env, PATH=str(tools))
        r = run(str(tools / "python3"), str(INSTALL), "--scope", "project", str(self.root),
                check=False, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("found no agent tool", r.stderr)
        (self.home / ".codex").mkdir()
        out = run(str(tools / "python3"), str(INSTALL), "--scope", "project", str(self.root),
                  env=env).stdout
        self.assertIn("detected Codex", out)
        self.assertTrue((self.root / "AGENTS.md").is_symlink())
        self.assertFalse((self.root / "CLAUDE.md").exists())
        (self.home / ".gemini").mkdir()              # Gemini alone is not Antigravity
        out = run(str(tools / "python3"), str(INSTALL), "--scope", "user", env=env).stdout
        self.assertIn("detected Codex (--tool", out)
        (self.home / ".gemini/antigravity-cli").mkdir()
        out = run(str(tools / "python3"), str(INSTALL), "--scope", "user", env=env).stdout
        self.assertIn("detected Codex and Antigravity", out)


class InstallUser(unittest.TestCase):
    def test_links_per_tool_and_reruns(self):
        home = Path(tempfile.mkdtemp())
        env = dict(os.environ, HOME=str(home))
        try:
            out = run("python3", str(INSTALL), "--tool", "codex", "--scope", "user",
                      env=env).stdout
            self.assertIn("created", out)
            self.assertTrue((home / ".agents" / "skills" / "partitur" / "SKILL.md").is_file())
            self.assertEqual(len(skill_files(home / ".agents/skills")), 1)
            self.assertFalse((home / ".claude").exists())
            out = run("python3", str(INSTALL), "--tool", "all", "--scope", "user",
                      env=env).stdout
            self.assertRegex(out, r"kept\s+\.agents/skills/partitur")
            self.assertRegex(out, r"created\s+\.claude/skills/partitur")
            (home / ".claude" / "skills" / "partitur").unlink()
            (home / ".claude" / "skills" / "partitur").mkdir()
            out = run("python3", str(INSTALL), "--tool", "claude", "--scope", "user",
                      env=env).stdout
            self.assertRegex(out, r"differs\s+\.claude/skills/partitur")
            (home / ".claude" / "skills" / "partitur").rmdir()
            run("python3", str(INSTALL), "--tool", "all", "--scope", "user", env=env)
            out = run("python3", str(INSTALL), "--tool", "all", "--scope", "user",
                      "--uninstall", env=env).stdout
            self.assertRegex(out, r"removed\s+\.agents/skills/partitur")
            self.assertFalse((home / ".claude" / "skills" / "partitur").is_symlink())
        finally:
            shutil.rmtree(home)

    def test_present_links_followed_where_one_tool_detected(self):
        """The user scope's sides are its links to a Partitur clone: install
        reports them, and --uninstall removes them, whatever is detected."""
        home = Path(tempfile.mkdtemp())
        try:
            bin_dir = home / "bin"
            bin_dir.mkdir()
            for name in ("git", "python3"):
                (bin_dir / name).symlink_to(shutil.which(name))
            env = dict(os.environ, HOME=str(home), PATH=str(bin_dir))
            py = str(bin_dir / "python3")

            def user(*extra, tool=None):
                return run(py, str(INSTALL), *(["--tool", tool] if tool else []),
                           "--scope", "user", *extra, env=env).stdout

            other = home / "release-x"            # another Partitur clone
            shutil.copytree(HERE, other, symlinks=True,
                            ignore=shutil.ignore_patterns(".git", "__pycache__"))
            user(tool="claude")
            (home / ".agents" / "skills").mkdir(parents=True)
            codex = home / ".agents" / "skills" / "partitur"
            codex.symlink_to(other)
            out = user()                           # only ~/.claude: Claude Code detected
            self.assertIn("tools      Claude Code (detected), Codex (present)", out)
            self.assertRegex(out, rf"kept\s+\.agents/skills/partitur\s+\(installed already, "
                                  rf"links {re.escape(str(other))}, not this Partitur; "
                                  r"--uninstall --tool codex removes it\)")
            codex.unlink()
            codex.symlink_to(HERE)
            out = user()
            self.assertRegex(out, r"kept\s+\.agents/skills/partitur\s+\(installed already; "
                                  r"--uninstall --tool codex removes it\)")
            self.assertTrue(codex.is_symlink())
            out = user("--uninstall")
            self.assertIn("tools      Claude Code (present), Codex (present)", out)
            self.assertRegex(out, r"removed\s+\.agents/skills/partitur")
            self.assertRegex(out, r"removed\s+\.claude/skills/partitur")
            self.assertFalse(codex.is_symlink())
            # --tool removes only that side; a link to something else stays
            user(tool="all")
            notes = home / "notes"
            notes.mkdir()
            claude = home / ".claude" / "skills" / "partitur"
            claude.unlink()
            claude.symlink_to(notes)
            out = user("--uninstall", tool="claude")
            self.assertIn("tools      Claude Code (--tool)\n", out)
            self.assertRegex(out, r"differs\s+\.claude/skills/partitur\s+\(not a link to a "
                                  r"Partitur clone")
            self.assertEqual(os.readlink(claude), str(notes))
            self.assertTrue(codex.is_symlink())
            out = user("--uninstall")
            self.assertIn("tools      Codex (present), Antigravity (present)\n", out)
            self.assertFalse(codex.is_symlink())
            self.assertTrue(claude.is_symlink())
        finally:
            shutil.rmtree(home)

if __name__ == "__main__":
    unittest.main()
