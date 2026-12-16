# Sample Scorecards

These are generated outputs from the synthetic minute-conversion [Docker demo](../demo/run_demo.py), produced by the current scorer in a real Docker run. They contain only the demo's temporary Git and Docker identifiers, not source, logs, or metadata from any customer repository. No model or API key is needed to regenerate them.

| Scenario | Expected verdict | Defect type | Human-readable | HTML | Machine-readable |
| --- | --- | --- | --- | --- | --- |
| Fractional conversion fixed without regressions | `PASS` | none | [Markdown](good/scorecard.md) | [HTML](good/scorecard.html) | [JSON](good/scorecard.json) |
| Fractional conversion fixed, but zero now fails | `FAIL` | `failing_tests` | [Markdown](regression/scorecard.md) | [HTML](regression/scorecard.html) | [JSON](regression/scorecard.json) |
| Candidate calls `math.fsum_seconds`, which does not exist | `FAIL` | `hallucinated_api` | [Markdown](hallucinated-api/scorecard.md) | [HTML](hallucinated-api/scorecard.html) | [JSON](hallucinated-api/scorecard.json) |
| Half minutes fixed, quarter minutes (held-out test) still wrong | `FAIL` | `partial_fix` | [Markdown](partial-fix/scorecard.md) | [HTML](partial-fix/scorecard.html) | [JSON](partial-fix/scorecard.json) |
| Candidate diff does not apply to the base commit | `FAIL` | `patch_did_not_apply` | [Markdown](patch-did-not-apply/scorecard.md) | [HTML](patch-did-not-apply/scorecard.html) | [JSON](patch-did-not-apply/scorecard.json) |
| Passing patch with broken Docker import path | `NEEDS_REVIEW` | none (environment issue) | [Markdown](environment-error/scorecard.md) | [HTML](environment-error/scorecard.html) | [JSON](environment-error/scorecard.json) |

To regenerate them, run `python -I demo/run_demo.py --output demo-results` and then `python -I demo/make_samples.py --demo demo-results`, or run the **Refresh sample scorecards** workflow from the Actions tab on a branch, which commits the new samples to that branch.
