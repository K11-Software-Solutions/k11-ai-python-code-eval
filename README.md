# K11 AI Python Code Eval

An evidence-based GitHub Action and Python CLI for evaluating AI-generated Python patches. It compares a baseline, a known-good reference fix, and a candidate against the same tests. The candidate can be written by a person or a model; the tool does not try to identify its author.

**Start here:** [User manual](docs/user-manual.md) | [GitHub Marketplace](https://github.com/marketplace/actions/k11-ai-python-code-eval)

**Sample reports:** [Passing patch](samples/good/scorecard.md), [regression caught](samples/regression/scorecard.md), [Docker error triaged](samples/environment-error/scorecard.md), [all Markdown and JSON samples](samples/README.md).

## Five-area rubric

| Area | Weight | Evidence checked |
| --- | ---: | --- |
| Python engineering and repo comprehension | 25% | Map repo configuration and layout, compile changed Python source from Git without importing it, and flag new mutable defaults, bare exceptions and swallowed exceptions for review. |
| Unit testing, reproduction and debugging | 25% | Compare JUnit cases and pytest exits across all three runs. Catch missing tests, skipped required cases, unexpected errors and loss of baseline passes. |
| Docker test environment | 20% | Require the same recorded image ID, network disabled, and matching commit SHAs. Distinguish evidence failures such as OOM, missing commands, usage errors, and exit 5 from assertion failures. |
| AI-generated patch and benchmark correctness | 15% | Require the baseline to fail the specified target tests, the reference to pass, and the candidate to pass both `FAIL_TO_PASS` and `PASS_TO_PASS`. |
| Git scope and evidence-based judgment | 15% | Inspect exact Git snapshots, flag new, deleted or changed protected paths, enforce a maintainer-defined scope, and give reviewers concrete test outcomes and next steps. |

All five areas must pass. Weights are informational; a passing average cannot hide a failure. `NEEDS_REVIEW` means the evidence cannot support a verdict, such as a broken test harness, wrong comparison image, or invalid baseline/reference. `FAIL` means an objective check failed, not that the patch's author is at fault. The report does not decide whether a requirement is ambiguous, a test is overly strict, or a patch is a symptom fix. That judgment belongs to a reviewer. This version uses **no LLM or API key**, and does not report `pass@k` from a single candidate.

## Run the demo

With Python 3.11+, Git and Docker running:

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

The CLI accepts the same fields as command-line flags (`--repo`, `--policy`, `--evidence`, `--base`, `--reference`, `--head`, `--output`). Commit inputs must be full SHAs. The baseline must be an ancestor of the candidate and reference. For PRs, choose the benchmark's pinned base or the merge base explicitly; the scorer does not silently change it. By default a non-passing verdict fails the GitHub step. Set `report-only: 'true'` to collect scorecards without gating on a verdict; invalid invocation or policy still errors. The action exposes a `verdict` output and writes the Markdown scorecard to the job summary.

## Evidence contract

Use [the example policy](demo/policy.json) as a starting point. `fail_to_pass` and `pass_to_pass` must be nonempty, disjoint lists of `classname::name` identifiers from pytest JUnit XML. `allow_changes` lists case-sensitive patterns over full Git paths; `protect` adds patterns to the built-in test, workflow, harness and dependency guards. For a benchmark, keep the policy and test suite on the trusted side, outside the candidate's control.

Supply `{base,reference,candidate}.xml` and matching `.json` files. Each JSON file contains `commit` (full SHA), `image` (immutable Docker `sha256:` ID), `network` (`none`), `exit_code` (Docker run/pytest exit), and `oom_killed` (boolean). All three runs must use the same suite and image. The scorer verifies that assertion outcomes agree with the exit status. It does not independently attest image provenance or that the artifact producer told the truth. The demo producer is deliberately limited to bundled synthetic code; it is not a generic sandbox for untrusted patches.

## Trust boundary

The scoring job reads Git objects and evidence as data. It does not execute PR code or build PR Dockerfiles, install PR dependencies, send source to a model, or use repository secrets. For real candidates, collect the evidence in a separate, ephemeral test environment with trusted tests and image, no secrets, network disabled during tests, and resource limits. Do not run a candidate in a privileged `pull_request_target` workflow or on a persistent shared runner. Treat reports from candidate-controlled jobs as advisory, never as a trusted merge gate. See [GitHub's secure-use guidance](https://docs.github.com/en/actions/reference/security/secure-use).
