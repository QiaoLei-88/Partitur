# Choosing tests for Partitur

## At each commit

Start with the first row. For each changed path, add the tests from its
first matching row. A trailing slash matches a directory and its contents,
and a wildcard matches within one directory. Paths are checkout-relative.
An unlisted path calls for the whole suite. Run the union once.

| Changed path | Tests |
| --- | --- |
| Any change | `test_repo.Repo` |
| `project/bin/ptt`, `project/bin/lib/ptt.py`, `project/bin/lib/ptt_core.py` | `test_ptt.Ptt`, `test_ptt.Holding`, `test_ptt.Tasks`, `test_ptt.Requests`, `test_ptt.Record`, `test_ptt.Reading`, `test_ptt.Seed`, `test_tools.RunGc`, `test_tools.Workspace`, `test_tools.InstalledTools` |
| `project/bin/lib/ptt_holding.py` | `test_ptt.Holding`, `test_ptt.Ptt`, `test_tools.InstalledTools` |
| `project/bin/lib/ptt_tasks.py` | `test_ptt.Tasks`, `test_ptt.Ptt`, `test_tools.RunGc` |
| `project/bin/lib/ptt_requests.py` | `test_ptt.Requests`, `test_ptt.Ptt` |
| `project/bin/lib/ptt_record.py` | `test_ptt.Record`, `test_ptt.Ptt` |
| `project/bin/lib/ptt_reading.py` | `test_ptt.Reading`, `test_ptt.Ptt`, `test_tools.RunGc`, `test_tools.InstalledTools` |
| `project/bin/lib/ptt_seed.py` | `test_ptt.Seed`, `test_ptt.Ptt` |
| `project/bin/pr`, `project/bin/lib/pr.py` | `test_ptt.Ptt`, `test_ptt.Holding`, `test_ptt.Tasks`, `test_ptt.Requests`, `test_ptt.Record`, `test_ptt.Reading`, `test_ptt.Seed`, `test_tools.Workspace`, `test_tools.RunGc`, `test_tools.BytecodeCache`, `test_tools.InstalledTools` |
| `project/bin/test-run`, `project/bin/lib/test-run.py` | `test_tools.RunGc`, `test_tools.Workspace` |
| `project/bin/lib/partitur_loader.py`, `tests/support.py` | Whole suite |
| `templates/` | `test_ptt.Ptt`, `test_ptt.Holding`, `test_ptt.Tasks`, `test_ptt.Requests`, `test_ptt.Record`, `test_ptt.Reading`, `test_ptt.Seed`, `test_tools.RunGc`, `test_tools.Workspace`, `test_tools.InstallProject`, `test_tools.InstalledTools`, `test_tools.InstallUser` |
| `bin/install`, `bin/bootstrap`, `SKILL.md`, `RELEASE-NOTES.md`, `project/` | `test_tools.InstallProject`, `test_tools.InstalledTools`, `test_tools.InstallUser` |
| `*.md`, `flows/`, `roles/`, `tests/MAP.md`, `tests/select` | First row only |
| `tests/test_*.py` | Changed test classes, or their module for shared changes |

From the checkout root, stage the change and run `tests/select`. It reads
the map and changed files from the Git index. It prints whitespace-separated
unittest arguments, or `discover -s tests` for the whole suite. With an
empty diff it prints the first row. Check selection succeeds before running
the tests and committing:

```sh
if selected=$(tests/select) && PYTHONPATH=tests python3 -m unittest $selected; then
    git commit
fi
```

Run the tests against the staged contents when the working copy differs.
For changes confined to test methods, the selector names their classes.
Shared test code selects its module. Renames include both paths, and
removing a test module selects discovery against the remaining tree.

## At a request and at review

Run the whole suite once at the head of a new request:

```sh
python3 -m unittest discover -s tests
```

This run includes installation tests that exercise the installed tools.
For a reply, run `tests/select <tested-commit>` in the clean checkout
to select paths changed since the cited run. Cite both runs. At review,
give a reason for a rerun, such as a different merge tree, missing
evidence, or a specific doubt, and run the smallest selection that
answers it.

## Whole suite through subprocesses

By default the `PttCase.ptt` helper runs the installed entry script as a fresh
module inside the test runner. Lock and concurrency cases still start
separate processes. For the following checks, run all ordinary command
calls through subprocesses too:

```sh
PARTITUR_TEST_SUBPROCESS=1 python3 -m unittest discover -s tests
```

- Before each release.
- When 64 commits have passed on `master` since the last such run. The
  integrator keeps the tested commit in `handoff/integrator.md` and counts
  with `git rev-list --count <tested-commit>..master`.
- At the head of a request changing `ptt.main()`, a tool entry script, the
  tool loader, or the records lock.

The entry point includes `run_main()`: argument and hook input handling, the
primary records checkout check, command dispatch, and acquisition of the
writer lock. A records-lock change includes its location, owner identity,
acquisition, release, stale-owner recovery, and refusal or force behavior.
