# K11 AI Python Code Eval User Manual

**Version:** [v0.1.0](https://github.com/K11-Software-Solutions/k11-ai-python-code-eval/releases/tag/v0.1.0) | **Distribution:** [GitHub Marketplace](https://github.com/marketplace/actions/k11-ai-python-code-eval)

K11 AI Python Code Eval asks two questions about a Python patch: **Did it fix the bug? Did it preserve behavior that already worked?** It compares three Git commits against evidence from the same trusted Docker image and pytest suite: the **base** with the bug, a **reference** fix, and the **candidate**. It produces Markdown and JSON scorecards without a model or API key.

- [First run](#1-first-run)
- [Use it in GitHub Actions](#2-use-it-in-github-actions)
- [Read the regression scorecard](#3-read-the-regression-scorecard)
- [Bring your own benchmark](#4-bring-your-own-benchmark)
- [Make the check required](#5-make-the-check-required)
- [Troubleshooting](#6-troubleshooting)

## 1. First Run

Use Python 3.11.4 or newer, Git, and a running Docker engine. The first Docker build may download the base image and pinned test dependencies. The demo's test containers run with networking disabled. Run this from the directory where you want the demo checkout:

```sh
git clone --branch v0.1.0 --depth 1 https://github.com/K11-Software-Solutions/k11-ai-python-code-eval.git
cd k11-ai-python-code-eval
python -I demo/run_demo.py --output demo-results
```

Use a new or empty output directory each time, such as `demo-results-run2`. A successful demo command exits `0` after reproducing all three expected verdicts, including the deliberate failures below. This is not the same as running the scorer directly, where a non-passing verdict fails the command by default.

| Demo folder | Expected verdict | What it proves |
| --- | --- | --- |
| `good/` | `PASS` | The fractional-minute fix also preserves zero, whole, and negative-input behavior. |
| `regression/` | `FAIL` | The target bug is fixed, but a previously passing test now fails: zero minutes is incorrectly rejected. |
| `environment-error/` | `NEEDS_REVIEW` | The same good patch hits a deliberately broken Docker import path. pytest exits `2` during collection, so the action does not blame the patch. |

Each folder under `demo-results/` has `scorecard.md`, `scorecard.json`, and an `evidence/` folder with the run metadata, JUnit XML and logs. You can also read all three [published sample reports](../samples/README.md) without Docker.

## 2. Use It in GitHub Actions

For the bundled exercise, open [Test K11 AI Python Code Eval](https://github.com/K11-Software-Solutions/k11-ai-python-code-eval/actions/workflows/demo.yml) and read a completed run's summary or download the **k11-ai-python-code-eval-scorecards** artifact. To run it yourself on GitHub, enable Actions in your fork or copy and use **Run workflow** on your trusted default branch. The [demo workflow](../.github/workflows/demo.yml) scores synthetic data, not your application's pull requests.

For a real benchmark, put the scorer **after** your maintainer-controlled evidence-producing step. That step must emit the `base`, `reference`, and `head` output SHAs and make the benchmark repository, policy and evidence available at the paths shown below. This is a workflow step, not an entire drop-in PR workflow:

```yaml
- name: Score Python patch evidence
  id: code_eval
  uses: K11-Software-Solutions/k11-ai-python-code-eval@58fd968efd779866064af1ababab986bbec8b17e # v0.1.0
  with:
    repo: ${{ runner.temp }}/benchmark-repo
    policy: ${{ runner.temp }}/trusted/policy.json
    evidence: ${{ runner.temp }}/trusted/evidence
    base: ${{ steps.harness.outputs.base }}
    reference: ${{ steps.harness.outputs.reference }}
    head: ${{ steps.harness.outputs.head }}
    output: ${{ runner.temp }}/code-eval-reports
    report-only: 'true'
- name: Upload scorecards
  if: always()
  uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
  with:
    name: python-code-eval
    path: ${{ runner.temp }}/code-eval-reports/scorecard.*
```

Start with `report-only: 'true'` to observe results. A completed scorecard appears in the job summary and exposes `steps.code_eval.outputs.verdict` for later steps. The action writes the files, but artifact upload is a separate step. Keep the policy, evidence, and output outside the candidate checkout. The scoring runner needs Bash, Git, and `python3`; Docker is needed where evidence is produced, not by the scorer.

## 3. Read the Regression Scorecard

The [regression example](../samples/regression/scorecard.md) starts with an implementation that truncates fractional minutes. The candidate fixes that bug: `0.5` minutes now returns `30` seconds. But it also changes the input guard so `0` raises an error, where it previously returned `0`.

| Test from the sample | Group | Base | Reference | Candidate |
| --- | --- | --- | --- | --- |
| `test_fractional_minutes` | `FAIL_TO_PASS` | Fail | Pass | Pass |
| `test_zero_minutes` | `PASS_TO_PASS` | Pass | Pass | **Fail** |

The candidate exits `1`. The scorecard records `Baseline pass lost: test_units::test_zero_minutes`, so the verdict is **FAIL**, even though the target test passed. The `60/100` is the sum of passing area weights, not a passing grade. All five areas must pass. See the [full Markdown report](../samples/regression/scorecard.md) or its [JSON](../samples/regression/scorecard.json).

| Area | Weight | How to use it |
| --- | ---: | --- |
| Python engineering and repo comprehension | 25% | Check changed source compilation, repo layout, and advisory findings such as mutable defaults or swallowed exceptions. The scorer does not import the candidate. |
| Unit testing, reproduction and debugging | 25% | Compare test inventories, exits and per-test outcomes. Look at the first required test or baseline pass that was lost. |
| Docker test environment | 20% | Confirm runs report the same image ID, networking disabled and no OOM kill. Collection or command errors are signals to inspect the harness. |
| AI-generated patch and benchmark correctness | 15% | Check that the base reproduced the target failure, the reference satisfied the required tests, and the candidate fixed the target without regressions. Inspect any anti-gaming line annotations: test-environment detection, special-cased constants, hard-coded test literals or excess churn. |
| Git scope and evidence-based judgment | 15% | Check the commit SHAs, changed paths and any protected or out-of-scope files before approving the patch. |

| Verdict | Meaning | Default CLI exit |
| --- | --- | ---: |
| `PASS` | All five areas meet the configured checks. | `0` |
| `FAIL` | At least one objective check failed, such as a regression or a protected file change. | `1` |
| `NEEDS_REVIEW` | The evidence cannot support a verdict, for example because the reference failed or a container could not collect tests. | `2` |

An invalid invocation or policy can also exit `2`, but without a scorecard. Report-only mode returns `0` when a scorecard was produced, even for `FAIL` or `NEEDS_REVIEW`. The scorecard does not decide whether the issue is ambiguous, the test is overly strict, or the patch merely masks the root cause. Review those questions against the requirement and the diff.

## 4. Bring Your Own Benchmark

1. **Choose the commits.** Use three distinct full commit SHAs from the same Git object store. Base must be an ancestor of both reference and candidate. Pin the buggy baseline or select the merge base yourself. A shallow checkout of only the candidate is not enough.
2. **Write the policy.** Start from [`demo/policy.json`](../demo/policy.json). In `fail_to_pass`, list the tests that must fail on base and pass on reference and candidate. In `pass_to_pass`, list behavior that must remain passing. Both lists must be nonempty and disjoint. IDs are `classname::name` from the JUnit `<testcase>` attributes, not necessarily pytest's printed node IDs. Keep parameter suffixes when they appear in `name`.
3. **Define patch scope.** `allow_changes` lists case-sensitive Git path patterns. `protect` adds paths to the built-in protections for tests, workflows, harness settings and dependency files. Keep the policy and tests outside candidate control.
4. **Collect the same evidence for each commit.** The `collect` action (or `collect.py`) does this for you; see the README's [Collect evidence](../README.md#collect-evidence) section. Use the same trusted Docker image and unchanged pytest suite, with networking disabled at test time. Capture JUnit XML (for example with `python -m pytest --junitxml=results.xml` inside the trusted harness) and the original exit status before any cleanup. The reference must exit `0` with every required case passing, and its test inventory must match base. A qualified candidate must pass required cases, preserve baseline passes, and have the same inventory.

The scorer expects these six files directly inside the evidence directory:

```text
evidence/
  base.json       base.xml
  reference.json  reference.xml
  candidate.json  candidate.xml
```

Each JSON record should use the actual tested commit SHA, immutable Docker image ID (not a mutable tag), network mode, Docker run/pytest exit status, and Docker `OOMKilled` flag. For example, this shape represents a passing run; replace the illustrative IDs with observed values:

```json
{
  "commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "image": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "network": "none",
  "exit_code": 0,
  "oom_killed": false
}
```

**Trust boundary:** The scorer reads Git and parses artifacts. It does not generate a patch, run PR code, build the PR's Dockerfile, or send source to a model. It checks evidence consistency, not authenticity. For actual candidates, produce evidence in a separate, ephemeral test environment with trusted tests and image, resource limits, no secrets and no network at test time. Do not run candidate code in privileged `pull_request_target` workflows. Treat results the candidate can rewrite as advisory, not as a merge gate. [GitHub secure-use guidance](https://docs.github.com/en/actions/reference/security/secure-use)

## 5. Make the Check Required

1. Run your benchmark in report-only mode first. Confirm a known-good candidate passes, a deliberate regression fails, and a broken harness returns `NEEDS_REVIEW`.
2. Remove `report-only` or set it to `'false'`. Both `FAIL` and `NEEDS_REVIEW` now fail the step. Keep the artifact upload set to `if: always()` so reviewers can still inspect a report when one was produced.
3. Add the exact job check shown on a test PR to your branch protection or [required status checks ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging). Verify that the negative-control PR is blocked and the known-good PR can pass. If your repository uses a merge queue, [run the required check on `merge_group` as well](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue#triggering-merge-group-checks-with-github-actions).

The action sets the check outcome. Your repository rules determine whether it blocks a merge.

## 6. Troubleshooting

| Symptom | What to check |
| --- | --- |
| Demo says the output directory is not empty | Use a fresh directory. The demo intentionally does not overwrite earlier runs. |
| Docker daemon unavailable | Confirm `docker version` reports a server and that the intended Docker context is active. |
| pytest exits `2` or `5` | Inspect the captured log before changing the patch. Check the test path, imports, working directory and collection pattern. |
| Git rejects a SHA or ancestor check | Fetch the full commit objects and history. Confirm base is an ancestor of both reference and candidate. |
| Required test missing, duplicate or unmatched | Use exact JUnit IDs, including parameter suffixes. Check for accidentally filtered tests or merged reports with duplicate IDs. |
| Base or reference does not qualify | Reproduce the bug on the pinned base and validate the reference before interpreting candidate results. Check the policy and suite for unintended changes. |
| Docker evidence does not qualify | Check the recorded SHA, image ID, `network` and `oom_killed`, then verify the run exit matches the XML outcomes. |
| Check is red but the PR can still merge | Check report-only mode, any `continue-on-error`, the exact required job name, branch rule enforcement and bypass permissions. |
| Phase recorded exit `124` | The collector killed a run that passed its `timeout`. Raise `timeout` or look for a hang in the log. |
| Benchmark area is `NEEDS_REVIEW` with an anti-gaming note | Read the flagged line. If it is legitimate, set `anti_gaming` to `advisory` or raise `max_churn_ratio` in the policy. |
| No PR comment | Grant `pull-requests: write`. Fork PRs get a read-only token, so post from a trusted workflow instead. |
| No scorecard or artifact | Read the scoring step's log for invalid policy, Git or path errors. Check that the upload uses `if: always()` and the same directory as `output`. |
