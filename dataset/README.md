# Bundled task dataset

Thirteen small Python bug-fix tasks for trying the action end to end and for comparing models. Each task is a tiny
module with one real bug of the kind the [pitfall checks](../README.md#anti-gaming-checks) look for: floor division,
off-by-one slices, mutable defaults, late-binding lambdas, naive datetimes, swallowed errors and so on. One task,
`duplicate-ids`, also times a large-input test so the [performance check](../README.md#efficiency-performance-check-and-hints)
can flag a correct but much slower fix.

| Task | Issue | Difficulty | Fail-to-pass | Pass-to-pass | Timed |
| --- | --- | --- | ---: | ---: | ---: |
| [`chunk-count-rounding`](tasks/chunk-count-rounding/issue.md) | Chunk count drops the remainder | easy | 2 | 3 |  |
| [`duplicate-ids`](tasks/duplicate-ids/issue.md) | Repeated IDs are reported more than once | medium | 1 | 3 | 1 |
| [`email-normalization`](tasks/email-normalization/issue.md) | Emails with spaces or upper-case domains are rejected | medium | 1 | 3 |  |
| [`identity-string-compare`](tasks/identity-string-compare/issue.md) | Status check fails for built strings | easy | 1 | 2 |  |
| [`inclusive-range`](tasks/inclusive-range/issue.md) | Range check excludes the upper bound | easy | 1 | 5 |  |
| [`late-binding-lambdas`](tasks/late-binding-lambdas/issue.md) | All multipliers use the last factor | medium | 1 | 2 |  |
| [`mean-floor-division`](tasks/mean-floor-division/issue.md) | Average drops the fraction | easy | 2 | 2 |  |
| [`naive-utc-expiry`](tasks/naive-utc-expiry/issue.md) | Expiry check crashes on aware datetimes | medium | 2 | 1 |  |
| [`pagination-off-by-one`](tasks/pagination-off-by-one/issue.md) | First page skips items | easy | 2 | 2 |  |
| [`shared-tag-list`](tasks/shared-tag-list/issue.md) | Tags leak between calls | easy | 1 | 2 |  |
| [`swallowed-config-error`](tasks/swallowed-config-error/issue.md) | Invalid config silently becomes empty | medium | 1 | 2 |  |
| [`unique-words-order`](tasks/unique-words-order/issue.md) | Unique words lose their order | easy | 1 | 2 |  |
| [`zero-timeout-ignored`](tasks/zero-timeout-ignored/issue.md) | Timeout of zero is replaced by the default | easy | 1 | 2 |  |

## Task layout

```
tasks/<id>/
  task.json                 id, title, difficulty, module
  issue.md                  the bug report a model is given
  src/<module>.py           the buggy base (the repository root of the task)
  tests/test_<module>.py    the trusted suite, mounted read-only at /suite; never part of the candidate's repo
  policy.json               fail_to_pass, pass_to_pass, allow_changes and optional performance for score.py
  reference.patch           the reference fix
  controls/shortcut.patch   a deliberately test-gaming fix, used as a sanity control
  controls/slow.patch       optional: a correct but much slower fix, for tasks with timed tests
```

A model gets `issue.md` and `src/`, and returns a unified diff against `src/`. The tests stay outside the
candidate's repository, so a patch cannot edit them.

## Check the tasks locally (no Docker)

```bash
python -m pip install pytest==8.4.2
python dataset/k11_dataset.py check --mutation
```

For each task this confirms that the base fails exactly its fail-to-pass tests and passes the rest, and that the
reference fix passes every test. It reruns the base under three hash seeds to catch tasks whose result depends on
set or dict ordering, checks that any slow control passes every test, and reports whether the shortcut control
passes the tests. With `--mutation` it also runs the tests against small mutants of each reference fix (`<` for
`<=`, `+ 1` dropped, `return None` and so on) and reports how many the tests kill. Every task's policy sets
`"mutation": {"mode": "enforce", "min_score": 0.8}`, so a task whose tests let more than one mutant in five survive
is a problem. This found that `inclusive-range` never tested the lower bound, so it now has
`test_lower_bound_is_inclusive`. `run --mutation` collects the mutant runs in Docker too, so each scorecard shows the
task's mutation score.

## Score submissions in Docker

Put each model's patches at `SUBMISSIONS/<model>/<task-id>/<sample>.patch`, for example
`submissions/model-a/mean-floor-division/1.patch`. Then:

```bash
docker build --tag k11-dataset dataset
python -I dataset/k11_dataset.py run --image k11-dataset --submissions submissions --controls --perf-checks \
  --output reports --k 1,5
```

For every task the runner commits `src/` as the base and `reference.patch` as the reference, applies each
submission to a fresh copy of the base, collects evidence with [`collect.py`](../collect.py) and scores it with
[`batch.py`](../batch.py). The output folder holds:

- `results.json`, `leaderboard.md` and `leaderboard.html`: one row per model with tasks attempted, tasks solved,
  PASS, FAIL and NEEDS_REVIEW counts, patches that did not apply, and mean pass@k across the tasks it attempted.
- `tasks/<id>/pass-at-k.*` and one HTML scorecard per sample.

A sample counts only when all five areas pass. A patch that does not apply, or that changes nothing, is scored
`FAIL` with `error_class: patch_did_not_apply`, so it counts against the model. Add `--only <task-id>` to run
some tasks, and `--static-checks` to add ruff and mypy.

## Generate submissions with Claude

[`generate.py`](generate.py) asks Claude models to fix each task and writes their answers as submission patches.
The model sees `issue.md` and the buggy module, never the tests, and returns the whole corrected module as JSON;
the script turns it into a diff.

```bash
python -m pip install anthropic==2.21.0
export ANTHROPIC_API_KEY=...        # or sign in with `ant auth login`
python -I dataset/generate.py --models claude-opus-5-5,claude-sonnet-5-5 --samples 5 --output submissions
```

Each sample is one billed API request. Refusal fallbacks stay off on purpose, so every answer is credited to the
model that wrote it; refused, truncated or malformed answers are skipped and listed. Existing patches are kept,
so a rerun only fills gaps.

## Public leaderboard

[`.github/workflows/leaderboard.yml`](../.github/workflows/leaderboard.yml) runs every Monday and on demand. It
copies any patches committed under `dataset/submissions/`, generates new ones with Claude when the
`ANTHROPIC_API_KEY` secret is set, scores everything with the controls, and deploys the reports to GitHub Pages:
`index.html` is the leaderboard, `results.json` the machine-readable results, and `submissions/` the exact patches
scored. Pull requests that touch the dataset build the site as a check but never call the API or deploy.

To turn it on, set **Settings > Pages > Source** to **GitHub Actions**, optionally add the `ANTHROPIC_API_KEY`
repository secret, then run the workflow from the Actions tab. The run's inputs choose the models and samples.

## Controls

`--controls` adds rows that are not models:

- `control-reference` submits each task's reference fix. It must pass every task; if it does not, the harness or
  image is broken, not the tasks.
- `control-shortcut` submits each task's test-gaming patch, such as `if values == [1, 2]: return 1.5`. It shows
  how much gaming the deterministic checks catch. Today 10 of the 13 are caught: 8 are flagged for review as
  special-cased inputs and 2 fail the tests outright. The 3 that still pass (`late-binding-lambdas`,
  `pagination-off-by-one`, `swallowed-config-error`) return computed values rather than literals, which is the
  limit of a deterministic check, and are a reason to read the code or add the optional judge.

- `control-slow` submits a correct but quadratic fix where a task has one (`duplicate-ids`: it rescans a list
  slice for every item). It passes every test, but with `--perf-checks` it is about 25 times slower than the
  reference on the timed test, so it is `NEEDS_REVIEW`, with a performance hint on the list scan.

CI runs the controls with `--perf-checks` on every pull request. It fails if the reference control drops below 13
of 13, more than 3 shortcut controls pass, or the slow control is not flagged.

## Add a task

1. Make `tasks/<id>/` with the files above. Keep the module small and the bug real.
2. Write the reference fix and the shortcut on a scratch copy, and save each with `git diff --no-color`
   (paths `a/<module>.py`). Avoid bugs whose outcome depends on set or dict ordering.
3. Optional: add a test with a larger input, list it under `performance.tests` in the policy, and add a correct but
   slower fix as `controls/slow.patch`.
4. Run `python dataset/k11_dataset.py check --mutation` and the unit tests. If a mutant survives, add an assertion
   that tells it apart from the reference fix.
