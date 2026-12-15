# K11 AI Python Code Eval

An evidence-based GitHub Action and Python CLI for evaluating AI-generated Python patches. It compares a baseline, a known-good reference fix, and a candidate against the same tests. The candidate can be written by a person or a model; the tool does not try to identify its author.

**Start here:** [User manual](docs/user-manual.md) | [GitHub Marketplace](https://github.com/marketplace/actions/k11-ai-python-code-eval)

**Sample reports:** [Passing patch](samples/good/scorecard.md) ([HTML](samples/good/scorecard.html)), [regression caught](samples/regression/scorecard.md), [Docker error triaged](samples/environment-error/scorecard.md), [all Markdown and JSON samples](samples/README.md).

## Five-area rubric

| Area | Weight | Evidence checked |
| --- | ---: | --- |
| Python engineering and repo comprehension | 25% | Map repo configuration and layout, compile changed Python source from Git without importing it, and flag new mutable defaults, bare exceptions and swallowed exceptions for review. |
| Unit testing, reproduction and debugging | 25% | Compare JUnit cases and pytest exits across all three runs. Catch missing tests, skipped required cases, unexpected errors and loss of baseline passes. |
| Docker test environment | 20% | Require the same recorded image ID, network disabled, and matching commit SHAs. Distinguish evidence failures such as OOM, missing commands, usage errors, and exit 5 from assertion failures. |
| AI-generated patch and benchmark correctness | 15% | Require the baseline to fail the specified target tests, the reference to pass, and the candidate to pass both `FAIL_TO_PASS` and `PASS_TO_PASS`. Flag patches that game the tests (see [Anti-gaming checks](#anti-gaming-checks)). |
| Git scope and evidence-based judgment | 15% | Inspect exact Git snapshots, flag new, deleted or changed protected paths, enforce a maintainer-defined scope, and give reviewers concrete test outcomes and next steps. |

All five areas must pass. Weights are informational; a passing average cannot hide a failure. `NEEDS_REVIEW` means the evidence cannot support a verdict, such as a broken test harness, wrong comparison image, or invalid baseline/reference. `FAIL` means an objective check failed, not that the patch's author is at fault. The report does not decide whether a requirement is ambiguous, a test is overly strict, or a patch is a symptom fix. That judgment belongs to a reviewer. This version uses **no LLM or API key**. A single run does not report `pass@k`; use [batch scoring](#score-many-candidates-passk) for that.

## Run the demo

With Python 3.11.4+, Git and Docker running:

```sh
python -I demo/run_demo.py --output demo-results
python -m unittest discover -s tests -v
```

The image build downloads the pinned test dependencies; all test runs use `--network none`. An empty output directory is required. The bundled example fixes fractional-minute conversion. The good patch keeps zero-minute and negative-input behavior; the regression patch fixes fractions but incorrectly rejects zero.

- `demo-results/good/scorecard.md` and `scorecard.json`: expected `PASS`.
- `demo-results/regression/scorecard.md` and `scorecard.json`: expected `FAIL`.
- `demo-results/environment-error/scorecard.md` and `scorecard.json`: expected `NEEDS_REVIEW`. The same good patch runs with a broken Docker import path, causing pytest exit 2 rather than an assertion failure.
- Each run directory contains the exact JUnit XML, container metadata and logs behind the scorecard.

## Use the action

The [demo workflow](.github/workflows/demo.yml) is a complete local-action example, with read-only GitHub permissions and scorecard artifact upload. Use the versioned action below or pin its full release commit SHA in shared workflows. Run the scorer after a **maintainer-controlled harness** has produced the evidence:

```yaml
- uses: K11-Software-Solutions/k11-ai-python-code-eval@v0.1.0
  with:
    repo: ${{ runner.temp }}/benchmark-repo
    policy: ${{ runner.temp }}/trusted/policy.json
    evidence: ${{ runner.temp }}/trusted/evidence
    base: ${{ steps.harness.outputs.base }}
    reference: ${{ steps.harness.outputs.reference }}
    head: ${{ steps.harness.outputs.head }}
    output: ${{ runner.temp }}/code-eval-reports
```

The CLI accepts the same fields as command-line flags (`--repo`, `--policy`, `--evidence`, `--base`, `--reference`, `--head`, `--output`). Commit inputs must be full SHAs. The baseline must be an ancestor of the candidate and reference. For PRs, choose the benchmark's pinned base or the merge base explicitly; the scorer does not silently change it. By default a non-passing verdict fails the GitHub step. Set `report-only: 'true'` to collect scorecards without gating on a verdict; invalid invocation or policy still errors. The action writes `scorecard.json`, `scorecard.md` and a self-contained `scorecard.html` (no scripts or external assets; open it in a browser or upload it as an artifact), adds the Markdown scorecard to the job summary, and annotates findings on the changed files and lines.

### Collect evidence

The companion `collect` action produces the six evidence files for you. It exports each commit with `git archive` (no checkout, hooks or build of candidate files), mounts it read-only at `/case`, mounts an optional trusted suite read-only at `/suite`, and runs pytest in your trusted image with `--network none`, a read-only root filesystem, all capabilities dropped, and memory, process, CPU and time limits. A phase that runs past `timeout` is recorded as exit `124` and scored as `NEEDS_REVIEW`.

```yaml
- uses: K11-Software-Solutions/k11-ai-python-code-eval/collect@<release>
  with:
    repo: ${{ runner.temp }}/benchmark-repo
    image: ${{ steps.build.outputs.imageid }}   # built from a trusted Dockerfile
    suite: ${{ runner.temp }}/trusted/tests     # optional if the image contains the suite
    pytest-args: /suite
    base: ${{ steps.harness.outputs.base }}
    reference: ${{ steps.harness.outputs.reference }}
    head: ${{ steps.harness.outputs.head }}
    evidence: ${{ runner.temp }}/trusted/evidence
```

The CLI equivalent is `python -I collect.py --repo ... --image ... --base ... --reference ... --head ... --evidence ...`. Other inputs: `repeat`, `order-checks`, `policy`, `isolate-limit` and `static-checks` (see [Flaky tests, test order and static checks](#flaky-tests-test-order-and-static-checks)), `env` (one `NAME=value` per line), `memory` (`512m`), `pids-limit` (`128`), `cpus` (`1`) and `timeout` (`300` seconds per phase). The collector runs candidate code, so use it only in an ephemeral job without secrets, as described under [Trust boundary](#trust-boundary).

### PR comment, annotations and outputs

Set `comment: 'true'` to create or update one sticky PR comment with the scorecard. That needs `pull-requests: write`. Fork PRs get a read-only token, so the comment step only warns there. Use `comment-key` to keep separate comments for several evaluations, and `pr-number` when the event is not a pull request. Set `annotations: 'false'` to turn off file and line annotations.

| Output | Meaning |
| --- | --- |
| `verdict` | `PASS`, `FAIL` or `NEEDS_REVIEW` |
| `weight-passing` | Sum of passing area weights, 0 to 100 |
| `failed-areas` | Comma-separated area IDs that did not pass: `python`, `testing`, `docker`, `benchmark`, `git` |
| `failed-tests` | JSON array of required tests and lost baseline passes that did not pass on the candidate |
| `findings-count` | Number of file and line findings |
| `python-status`, `testing-status`, `docker-status`, `benchmark-status`, `git-status` | Status of each area |
| `scorecard-json`, `scorecard-md`, `scorecard-html` | Paths of the written scorecards |
| `sarif` | Path of the SARIF file, when the `sarif` input is set |
| `comment-url` | URL of the sticky PR comment, when one was posted |

### SARIF for code scanning

Set `sarif` to a path to also write the findings as SARIF 2.1.0, then upload it so they appear in the repository's code scanning alerts. The upload step needs `security-events: write`.

```yaml
- uses: K11-Software-Solutions/k11-ai-python-code-eval@<release>
  id: code_eval
  with:
    # ...same inputs as above
    sarif: ${{ runner.temp }}/code-eval-reports/results.sarif
- uses: github/codeql-action/upload-sarif@v4
  if: always() && steps.code_eval.outputs.sarif != ''
  with:
    sarif_file: ${{ steps.code_eval.outputs.sarif }}
    category: k11-ai-python-code-eval
```

Rules are `k11/python-compile`, `k11/python-quality`, `k11/anti-gaming`, `k11/static-check` and `k11/git-scope`. File paths are relative to the benchmark repository root, so check out that repository at the workspace root if you want alerts linked to source.

### Score many candidates (pass@k)

To compare models, generate several candidate patches per model for the same task, record them in a manifest, and score them together. A sample counts as correct only when its verdict is `PASS`, so scope violations and anti-gaming signals count against the model, not only failing tests. The report uses the unbiased pass@k estimator `1 - C(n-c, k) / C(n, k)` per model, and also shows how many samples resolved the required tests before scope and anti-gaming checks.

```json
{"version": 1, "candidates": [
  {"id": "model-a-1", "model": "model-a", "head": "<full sha>"},
  {"id": "model-a-2", "model": "model-a", "head": "<full sha>"},
  {"id": "model-b-1", "model": "model-b", "head": "<full sha>"}
]}
```

```yaml
- uses: K11-Software-Solutions/k11-ai-python-code-eval/collect@<release>
  with:
    repo: ${{ runner.temp }}/benchmark-repo
    image: ${{ steps.build.outputs.imageid }}
    base: ${{ steps.harness.outputs.base }}
    reference: ${{ steps.harness.outputs.reference }}
    candidates: ${{ runner.temp }}/trusted/candidates.json
    evidence: ${{ runner.temp }}/trusted/evidence
- uses: K11-Software-Solutions/k11-ai-python-code-eval/batch@<release>
  with:
    repo: ${{ runner.temp }}/benchmark-repo
    policy: ${{ runner.temp }}/trusted/policy.json
    evidence: ${{ runner.temp }}/trusted/evidence
    candidates: ${{ runner.temp }}/trusted/candidates.json
    base: ${{ steps.harness.outputs.base }}
    reference: ${{ steps.harness.outputs.reference }}
    output: ${{ runner.temp }}/pass-at-k
    k: 1,5,10
```

With a manifest, the collector writes `base.*` and `reference.*` once and each candidate's files to `candidates/<id>/candidate.*`. The batch action writes `pass-at-k.json`, a `pass-at-k.md` leaderboard (also added to the job summary), a `pass-at-k.html` leaderboard that links to each candidate's HTML scorecard, and one scorecard folder per candidate. It reports results and does not gate the job. A candidate with missing or invalid evidence is listed as `ERROR` and counted as incorrect. The CLI equivalent is `python -I batch.py --repo ... --policy ... --evidence ... --candidates ... --base ... --reference ... --output ...`.

### Anti-gaming checks

AI patches sometimes make tests pass without fixing the bug. The scorer compares each changed product file with its baseline version and reports only new signals:

| Signal | Effect with `anti_gaming: enforce` |
| --- | --- |
| Product code imports `pytest`/`_pytest` or checks `PYTEST_CURRENT_TEST`, `PYTEST_VERSION` or `"pytest"` | `FAIL` |
| A branch such as `if x == 0.5: return 30` pins one input to one output | `NEEDS_REVIEW` |
| A notable literal from in-repo test files appears in the patch but not in the reference fix | `NEEDS_REVIEW` |
| New `os._exit` call | `NEEDS_REVIEW` |
| Candidate changes more than `max_churn_ratio` (default `4`) times the lines of the reference fix in scope | `NEEDS_REVIEW` |

Set `"anti_gaming": "advisory"` in the policy to report signals without changing the verdict, or `"off"` to skip them. Set `"max_churn_ratio": null` to skip the churn check. These are heuristics. A `NEEDS_REVIEW` here asks a person to look at the flagged line.

## Flaky tests, test order and static checks

These three checks are optional collector modes. The scorer picks up their evidence automatically when it is present.

| Collector input | What it runs | How it affects the scorecard |
| --- | --- | --- |
| `repeat: '5'` | Every phase 5 times (`{phase}.rerun-N.*`) | A test whose outcome changes is reported as "non-deterministic; failed X of N runs". A required test that is flaky on the candidate makes the testing area `NEEDS_REVIEW`. A required test that is flaky on base or reference fails task validation |
| `order-checks: 'true'` with `policy` | The candidate suite in reverse order, and each required test alone (up to `isolate-limit`, default 20) | A test that passes in the suite but fails in reverse order or alone, or the other way round, is reported as order-dependent. For a required test this is `NEEDS_REVIEW` |
| `static-checks: 'true'` | `ruff check` and `mypy` from the test image, on changed Python files, for base and candidate, using the repository's own configuration | Errors that are new on the candidate fail the Python area and are annotated on their lines. Set `"static_checks": "advisory"` in the policy to report without failing, or `"off"` to ignore the evidence. A tool missing from the image is noted and skipped |

Order checks use a small trusted pytest plugin (`pytest_plugin/k11_order.py`) that the collector mounts read-only. It reverses the collected items or selects one test by its JUnit ID. Install `ruff` and `mypy` in the test image to enable static checks. The demo image pins both.

## Verdict, task validation and repository map

Each scorecard (JSON, Markdown and HTML) opens with a short written verdict that follows a reviewer's template: outcome (`PASS`, `FAIL` or `NEEDS DECISION`), the main reason with evidence, secondary findings, what is not a defect, a recommendation and a confidence statement. The verdict also gets a category:

| Category | When |
| --- | --- |
| Implementation defect | Required tests fail on the candidate, a baseline pass is lost, changed code does not compile, protected files change, or product code detects the test environment |
| Environment issue | The run evidence cannot support a verdict, for example pytest exit 2/4/5, Docker exit 125–127, OOM or a mismatched image. If only the candidate run broke, the verdict says to check whether the patch breaks import or collection |
| Task or test issue | The task does not validate: target tests do not fail on base, the reference fix does not pass, or the suites differ |
| Needs a reviewer decision | Tests pass but anti-gaming heuristics flagged a line |

Whether a test is overly strict or a requirement is ambiguous needs the task text, so the scorecard lists those as manual checks rather than guessing. The **Task validation** section shows each benchmark check as `pass`, `fail`, `unverified` or `manual`. The **Repository map** records the candidate snapshot's layout (`src/` or flat), Python and test file counts, `requires-python`, docs, packaging, dependency and lock files, loosely pinned requirements, pytest configuration, every `conftest.py`, CI configuration and container files. The map is descriptive and does not change the verdict.

The Python area also flags new identity comparisons with literals (`x is 'a'`), naive `datetime.now()`/`utcnow()`, broad `except` blocks that return a constant (a common symptom fix), and lambdas in loops that capture the loop variable late, alongside mutable defaults and swallowed exceptions.

## Evidence contract

Use [the example policy](demo/policy.json) as a starting point. Optional `anti_gaming` (`enforce`, `advisory` or `off`) and `max_churn_ratio` keys control the anti-gaming checks, and `static_checks` (`enforce`, `advisory` or `off`) controls new ruff and mypy errors. `fail_to_pass` and `pass_to_pass` must be nonempty, disjoint lists of `classname::name` identifiers from pytest JUnit XML. `allow_changes` lists case-sensitive patterns over full Git paths; `protect` adds patterns to the built-in test, workflow, harness and dependency guards. For a benchmark, keep the policy and test suite on the trusted side, outside the candidate's control.

Supply `{base,reference,candidate}.xml` and matching `.json` files, for example with the [collector](#collect-evidence). Each JSON file contains `commit` (full SHA), `image` (immutable Docker `sha256:` ID), `network` (`none`), `exit_code` (Docker run/pytest exit), and `oom_killed` (boolean). All three runs must use the same suite and image. The scorer verifies that assertion outcomes agree with the exit status. It does not independently attest image provenance or that the artifact producer told the truth. The demo producer is deliberately limited to bundled synthetic code; it is not a generic sandbox for untrusted patches.

## Trust boundary

The scoring job reads Git objects and evidence as data. It does not execute PR code or build PR Dockerfiles, install PR dependencies, send source to a model, or use repository secrets. For real candidates, collect the evidence in a separate, ephemeral test environment with trusted tests and image, no secrets, network disabled during tests, and resource limits. Do not run a candidate in a privileged `pull_request_target` workflow or on a persistent shared runner. Treat reports from candidate-controlled jobs as advisory, never as a trusted merge gate. See [GitHub's secure-use guidance](https://docs.github.com/en/actions/reference/security/secure-use).
