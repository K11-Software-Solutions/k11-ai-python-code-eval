# Sample Scorecards

These are generated outputs from the synthetic minute-conversion [Docker demo](../demo/run_demo.py). They contain only the demo's temporary Git and Docker identifiers, not source, logs, or metadata from any customer repository. The demo can regenerate all three cases without a model or API key.

| Scenario | Expected verdict | Human-readable | HTML | Machine-readable |
| --- | --- | --- | --- | --- |
| Fractional conversion fixed without regressions | `PASS` | [Markdown](good/scorecard.md) | [HTML](good/scorecard.html) | [JSON](good/scorecard.json) |
| Fractional conversion fixed, but zero now fails | `FAIL` | [Markdown](regression/scorecard.md) | [HTML](regression/scorecard.html) | [JSON](regression/scorecard.json) |
| Passing patch with broken Docker import path | `NEEDS_REVIEW` | [Markdown](environment-error/scorecard.md) | [HTML](environment-error/scorecard.html) | [JSON](environment-error/scorecard.json) |
