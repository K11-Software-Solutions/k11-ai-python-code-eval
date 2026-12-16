# K11 AI Python Code Eval User Manual

**Distribution:** [GitHub Marketplace](https://github.com/marketplace/actions/k11-ai-python-code-eval) | **Reference:** [README](../README.md)

K11 AI Python Code Eval asks two questions about a Python patch: **Did it fix the bug? Did it keep behavior that already worked?** It compares three Git commits against evidence from the same trusted Docker image and pytest suite: the **base** with the bug, a **reference** fix, and the **candidate**. It writes JSON, Markdown and HTML scorecards with a written verdict, without a model or API key.

- [1. First run](#1-first-run)
- [2. Read a scorecard](#2-read-a-scorecard)
- [3. Bring your own benchmark](#3-bring-your-own-benchmark)
- [4. Run it in GitHub Actions](#4-run-it-in-github-actions)
- [5. Check the evidence: reruns, test order and static checks](#5-check-the-evidence-reruns-test-order-and-static-checks)
- [6. Compare models with pass@k](#6-compare-models-with-passk)
- [7. Make the check required](#7-make-the-check-required)
- [8. Troubleshooting](#8-troubleshooting)

## 1. First Run

Use Python 3.11.4 or newer, Git and a running Docker engine. The first Docker build downloads the base image and the pinned test dependencies, including ruff and mypy. Test containers run with networking disabled.

```sh
git clone --depth 1 https://github.com/K11-Software-Solutions/k11-ai-python-code-eval.git
cd k11-ai-python-code-eval
python -I demo/run_demo.py --output demo-results
```

Use a new or empty output directory each time, such as `demo-results-run2`. The demo command exits `0` after reproducing all three expected verdicts, including the deliberate failures below. Running the scorer directly is different: there, a non-passing verdict fails the command by default.

| Demo folder | Expected verdict | What it proves |
| --- | --- | --- |
| `good/` | `PASS` | The fractional-minute fix also keeps zero, whole and negative-input behavior. |
| `regression/` | `FAIL` | The target bug is fixed, but a previously passing test now fails: zero minutes is rejected. |
| `environment-error/` | `NEEDS_REVIEW` | The same good patch hits a deliberately broken import path. pytest exits `2` during collection, so the patch is not blamed. |

Each folder has `scorecard.json`, `scorecard.md`, `scorecard.html` and an `evidence/` folder with the run metadata, JUnit XML and logs. Open `scorecard.html` in a browser; it has no scripts or external assets. You can also read the [published samples](../samples/README.md) without Docker.

To see the demo on GitHub, open [Test K11 AI Python Code Eval](https://github.com/K11-Software-Solutions/k11-ai-python-code-eval/actions/workflows/demo.yml) and download the **k11-ai-python-code-eval-scorecards** artifact from a completed run. That workflow also runs the collector, reruns, order checks, static checks, pass@k and SARIF on synthetic data.

## 2. Read a Scorecard

A scorecard has the same sections in JSON, Markdown and HTML:

1. **Header:** verdict, passing area weight and the three commit SHAs.
2. **Verdict:** outcome, category, the main reason with evidence, secondary findings, what is not a defect, a recommendation and a confidence statement.
3. **Rubric:** the five areas, each with its status and notes.
4. **Findings:** file and line findings from compile errors, Python pitfalls, anti-gaming signals, static checks and scope violations. These are also the annotations and the SARIF results.
5. **Task validation:** whether the benchmark task itself is sound.
6. **Required test evidence:** each `FAIL_TO_PASS` and `PASS_TO_PASS` test on base, reference and candidate.
7. **Repository map** and **changed paths.**

### The regression example

The [regression sample](../samples/regression/scorecard.md) starts with an implementation that truncates fractional minutes. The candidate fixes that bug: `0.5` minutes now returns `30` seconds. But it also changes the input guard so `0` raises an error, where it used to return `0`.

| Test from the sample | Group | Base | Reference | Candidate |
| --- | --- | --- | --- | --- |
| `test_fractional_minutes` | `FAIL_TO_PASS` | Fail | Pass | Pass |
| `test_zero_minutes` | `PASS_TO_PASS` | Pass | Pass | **Fail** |

The candidate exits `1` and the scorecard records `Baseline pass lost: test_units::test_zero_minutes`, so the verdict is **FAIL** even though the target test passed. The verdict category is *implementation defect*, and the verdict says to reclassify it as a flawed test only if the failing test asserts more than the task asks. The `60/100` is the sum of passing area weights, not a grade: all five areas must pass.

### The five areas

| Area | Weight | How to use it |
| --- | ---: | --- |
| Python engineering and repo comprehension | 25% | Read the repository map first. Then check compile errors, new Python pitfalls (mutable defaults, swallowed or broad exceptions, `is` with a literal, naive datetimes, late-binding lambdas) and, if collected, new ruff or mypy errors. The scorer never imports the candidate. |
| Unit testing, reproduction and debugging | 25% | Compare test inventories, exits and per-test outcomes. Look at the first required test or baseline pass that was lost, and at any non-deterministic or order-dependent test. |
| Docker test environment | 20% | Confirm the runs report the same image ID, networking disabled and no OOM kill. Collection, command and timeout errors point at the harness, not the code. |
| AI-generated patch and benchmark correctness | 15% | Check that the base reproduced the failure, the reference passed and the candidate fixed the target without regressions. Read any anti-gaming annotations. |
| Git scope and evidence-based judgment | 15% | Check the commit SHAs, changed paths and any protected or out-of-scope files. |

### Verdicts and categories

| Verdict | Meaning | Default CLI exit |
| --- | --- | ---: |
| `PASS` | All five areas meet the configured checks. | `0` |
| `FAIL` | At least one objective check failed. | `1` |
| `NEEDS_REVIEW` | The evidence cannot support a verdict, or a heuristic needs a person. The written verdict calls this `NEEDS DECISION`. | `2` |

An invalid invocation or policy also exits `2`, but without a scorecard. Report-only mode returns `0` whenever a scorecard was produced.

| Category | What to do |
| --- | --- |
| Implementation defect | Reject, or fix the test if the evidence shows it is overly strict. |
| Environment issue | Fix the harness or image and rerun before judging the patch. Exit codes 2, 4 and 5 (pytest) and 125, 126, 127, 137 and 124 (Docker, timeout) all land here. |
| Task or test issue | Validate the task: the target tests must fail on base and pass with the reference, in a stable environment. |
| Needs a reviewer decision | Read the flagged lines, or find the shared state, time or randomness behind an unstable test. |

The scorecard never decides whether a requirement is ambiguous or a test is overly strict, because that needs the task text. Task validation lists those as `manual` checks.

## 3. Bring Your Own Benchmark

1. **Choose the commits.** Use three distinct full commit SHAs from the same Git object store. Base must be an ancestor of both reference and candidate. Pin the buggy baseline or select the merge base yourself. A shallow checkout of only the candidate is not enough.
2. **Write the policy.** Start from [`demo/policy.json`](../demo/policy.json). List in `fail_to_pass` the tests that must fail on base and pass on reference and candidate, and in `pass_to_pass` the behavior that must keep passing. Both lists must be nonempty and disjoint. IDs are `classname::name` from the JUnit `<testcase>` attributes, not necessarily pytest's printed node IDs. Keep parameter suffixes when they appear in `name`.
3. **Define patch scope.** `allow_changes` lists case-sensitive Git path patterns the patch may change. `protect` adds paths to the built-in protections for tests, workflows, harness settings and dependency files.
4. **Tune the checks (optional).** `anti_gaming` and `static_checks` accept `enforce` (default), `advisory` or `off`. `max_churn_ratio` (default `4`) sets how much larger than the reference fix a patch may be before it needs review; `null` turns that check off. See the [policy reference](../README.md#policy-reference).
5. **Build a trusted test image.** Install pytest and your dependencies, plus `ruff` and `mypy` if you want static checks. Put the suite in the image or pass it as a trusted directory.
6. **Collect evidence.** Use the `collect` action or `collect.py`:

   ```sh
   python -I collect.py --repo benchmark-repo --image my-test-image:latest \
     --base <sha> --reference <sha> --head <sha> --evidence evidence \
     --suite trusted-tests --pytest-args /suite
   ```

   It writes `base`, `reference` and `candidate` `.json`, `.xml` and `.log` files into a new or empty directory. Add `--repeat`, `--order-checks --policy policy.json` or `--static-checks` for the checks in [section 5](#5-check-the-evidence-reruns-test-order-and-static-checks).
7. **Score.**

   ```sh
   python -I score.py --repo benchmark-repo --policy policy.json --evidence evidence \
     --base <sha> --reference <sha> --head <sha> --output reports
   ```

If you produce evidence with your own harness instead, write the six files yourself. Each JSON record needs the tested commit SHA, the immutable image ID (not a tag), the network mode, the run or pytest exit status and Docker's `OOMKilled` flag:

```json
{
  "commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "image": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "network": "none",
  "exit_code": 0,
  "oom_killed": false
}
```

**Trust boundary:** the scorer reads Git and parses artifacts; it does not run PR code, build the PR's Dockerfile or send source to a model. It checks that evidence is consistent, not that it is authentic. The collector does run candidate code, so run it in a separate, ephemeral job with a trusted image and tests, resource limits, no secrets and no network. Do not run candidate code in privileged `pull_request_target` workflows. Treat results the candidate can rewrite as advisory. See [GitHub's secure-use guidance](https://docs.github.com/en/actions/reference/security/secure-use).

## 4. Run It in GitHub Actions

The [README's example workflow](../README.md#use-the-actions) chains the collector, the scorer, an artifact upload and a SARIF upload. Keep the policy, evidence and output outside the candidate checkout. The scoring runner needs Bash, Git and `python3`; Docker is needed only where evidence is collected.

Start with `report-only: 'true'` to watch results without blocking anything. Each run then gives you:

- **Job summary:** the Markdown scorecard.
- **Annotations:** each finding on its file and line in the run and on the PR's files. Turn them off with `annotations: 'false'`.
- **PR comment:** with `comment: 'true'` and `pull-requests: write`, one comment kept up to date with the latest scorecard. Use `comment-key` when several evaluations report on one PR. Fork PRs get a read-only token, so the step only warns there.
- **SARIF:** with `sarif: <path>`, upload the file with `github/codeql-action/upload-sarif` and `security-events: write` to see findings as code scanning alerts.
- **Outputs:** `verdict`, `weight-passing`, `failed-areas`, `failed-tests`, `findings-count`, one status per area, and the scorecard, SARIF and comment paths. Later steps can branch on them, for example `if: steps.code_eval.outputs.testing-status == 'FAIL'`.
- **Files:** `scorecard.json`, `scorecard.md` and `scorecard.html` in `output`. Upload them with `actions/upload-artifact` and `if: always()`.

## 5. Check the Evidence: Reruns, Test Order and Static Checks

A single run can mislead. These collector modes test the evidence itself. They are off by default.

| Collector input (CLI flag) | What it does | What you see |
| --- | --- | --- |
| `repeat: '5'` (`--repeat 5`) | Runs every phase 5 times. | "Non-deterministic on candidate: X failed 2 of 5 runs." A flaky required test makes the testing area `NEEDS_REVIEW`; a flaky required test on base or reference fails task validation. Stable runs say "same outcome for every test across 5 runs". |
| `order-checks: 'true'` with `policy` (`--order-checks --policy`) | Runs the candidate suite in reverse order and each required test alone, up to `isolate-limit` (20). | "Order-dependent: X is pass in the full suite but failure when run alone." For a required test the testing area becomes `NEEDS_REVIEW`. |
| `static-checks: 'true'` (`--static-checks`) | Runs `ruff check` and `mypy` from the image on the changed Python files, for base and candidate, with the repository's own configuration. | Errors new on the candidate fail the Python area and appear as annotations and SARIF results. With `"static_checks": "advisory"` they are reported without failing. A tool missing from the image is noted and skipped. |

Each rerun or extra run costs one container. Start with `repeat: '3'` and order checks on a few tasks, then raise them where you suspect instability. Order checks use a small trusted pytest plugin that the collector mounts read-only; it selects tests by the same JUnit IDs as the policy, so no extra configuration is needed.

## 6. Compare Models with pass@k

1. Generate *n* candidate patches per model for the same task, each as a commit on top of the base.
2. List them in a manifest:

   ```json
   {"version": 1, "candidates": [
     {"id": "model-a-1", "model": "model-a", "head": "<full sha>"},
     {"id": "model-b-1", "model": "model-b", "head": "<full sha>"}
   ]}
   ```

   IDs use letters, digits, dots, dashes and underscores, up to 64 characters.
3. Collect with `candidates:` instead of `head:`. The collector runs base and reference once and each candidate into `candidates/<id>/`.
4. Score with the `batch` action or `python -I batch.py ... --candidates candidates.json --output pass-at-k --k 1,5,10`.

`pass-at-k.html` shows a leaderboard per model with PASS, FAIL, NEEDS_REVIEW, ERROR and resolved counts and pass@k bars, then one row per candidate linking to its HTML scorecard. A sample counts as correct only on `PASS`. Resolved counts samples whose required tests passed before scope and anti-gaming checks, so the gap between the two shows how often a model games the tests or strays out of scope. pass@k uses the unbiased estimator `1 - C(n-c, k) / C(n, k)`; with n = 10, c = 3 and k = 1 it gives 0.3. Values of k larger than n show as n/a.

### Use the bundled dataset

To compare models without building your own tasks, use [`dataset/`](../dataset/README.md). Give each model a task's `issue.md` and `src/`, save its diff to `submissions/<model>/<task-id>/<sample>.patch`, then run `python -I dataset/k11_dataset.py run --image k11-dataset --submissions submissions --controls --output reports --k 1,5`. `leaderboard.html` ranks models by mean pass@k across the tasks they attempted and links to every task's pass@k page. Keep `--controls` on: `control-reference` must solve every task, and `control-shortcut` shows how many test-gaming patches slip past the deterministic checks.

### Add an advisory LLM review

When a candidate passes but you are unsure it fixes the real bug, turn on `llm-judge` with an `anthropic-api-key` from a secret, and pass `issue:` if you have the task text. The scorecard gains an "Advisory LLM review" section that scores root cause, readability and scope from 1 to 5. Read it as a second opinion that points you at code to check. It never changes the verdict, so gate merges on the verdict alone. The review sends the diffs to the Anthropic API, so keep it off for code that must not leave your infrastructure.

## 7. Make the Check Required

1. Run your benchmark in report-only mode first. Confirm that a known-good candidate passes, a deliberate regression fails, and a broken harness returns `NEEDS_REVIEW`.
2. Remove `report-only` or set it to `'false'`. Both `FAIL` and `NEEDS_REVIEW` now fail the step. Keep the artifact upload on `if: always()` so reviewers can still read the report.
3. Add the exact job check shown on a test PR to your branch protection or [required status checks ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging). Verify that the negative-control PR is blocked and the known-good PR can pass. If your repository uses a merge queue, [run the required check on `merge_group` as well](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue#triggering-merge-group-checks-with-github-actions).

The action sets the check outcome. Your repository rules decide whether it blocks a merge. The `batch` action never gates a job; use it for reports.

## 8. Troubleshooting

| Symptom | What to check |
| --- | --- |
| Demo or collector says the output directory is not empty | Use a fresh directory. Neither overwrites earlier runs. |
| Docker daemon unavailable | Confirm `docker version` reports a server and that the intended Docker context is active. |
| pytest exits `2` or `5` | Inspect the captured `.log` before changing the patch. Check the test path, imports, working directory and collection pattern. If only the candidate fails this way, the patch may break import. |
| Phase recorded exit `124` | The collector killed a run that passed its `timeout`. Raise `timeout` or look for a hang in the log. |
| Git rejects a SHA or ancestor check | Fetch the full commit objects and history. Confirm base is an ancestor of both reference and candidate. |
| Required test missing, duplicate or unmatched | Use exact JUnit IDs, including parameter suffixes. Check for filtered tests or merged reports with duplicate IDs. |
| Base or reference does not qualify | Reproduce the bug on the pinned base and validate the reference before reading candidate results. Check the policy and suite for unintended changes. |
| Docker evidence does not qualify | Check the recorded SHA, image ID, `network` and `oom_killed`, then confirm the run exit matches the XML outcomes. |
| Benchmark area is `NEEDS_REVIEW` with an anti-gaming note | Read the flagged line. If it is legitimate, set `anti_gaming` to `advisory` or raise `max_churn_ratio`. |
| "Non-deterministic" or "Order-dependent" note | Look for time, randomness, network, shared module state, leftover files or dict and set ordering in the named test. Fix the test or environment, then rerun. |
| "Extra run problem: ... was not run alone" | The JUnit ID did not map to a pytest node, for example because of a custom `junit_family` or classname prefix. Check the ID in the XML. |
| "ruff: not installed" or "mypy: not installed" | Install the tool in the test image, or drop `static-checks`. |
| "mypy: did not finish cleanly" | mypy crashed or rejected its configuration (exit 2). Run it by hand in the image with the same files. |
| No PR comment | Grant `pull-requests: write`. Fork PRs get a read-only token, so post from a trusted workflow instead. |
| No SARIF alerts | Grant `security-events: write` to the upload step and check that `sarif` points inside a directory the job can read. |
| Check is red but the PR can still merge | Check report-only mode, any `continue-on-error`, the exact required job name, branch rule enforcement and bypass permissions. |
| No scorecard or artifact | Read the scoring step's log for invalid policy, Git or path errors. Check that the upload uses `if: always()` and the same directory as `output`. |
