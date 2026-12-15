# K11 AI Python Code Eval: FAIL

Passing area weights: 60/100. All five areas must pass.

- Base: `b9f3039545226a21debe44434f3250d70696b2e6`
- Reference: `e9c50e40c32d7b8730d6e4989854fa4a1849a88a`
- Candidate: `1bcb9fb989b2eb52f30d2ae521da02f64be4047a`

## Python engineering and repo comprehension (25%): PASS

- Repo map: no common configuration files found. Layout: flat or custom.
- Compiled 1/1 changed Python files without importing them.

## Unit testing, reproduction and debugging (25%): FAIL

- base: exit 1, 4 test(s)
- reference: exit 0, 4 test(s)
- candidate: exit 1, 4 test(s)
- test_units::test_zero_minutes: failure
- Baseline pass lost: test_units::test_zero_minutes

## Docker test environment (20%): PASS

- Same recorded image across all runs: sha256:3c28500b247d930124aaeea3cf42f42890ef77cd24a02ef7cdbe7848826bcf8f
- All runs recorded network=none and no OOM kill.

## AI-generated patch and benchmark correctness (15%): FAIL

- The qualified task did not resolve cleanly. Inspect the failing tests before classifying the cause.

## Git scope and evidence-based judgment (15%): PASS

- 1 changed paths; evaluated against the supplied scope.

## Required Test Evidence

| Test | Group | Base | Reference | Candidate |
| --- | --- | --- | --- | --- |
| test_units::test_fractional_minutes | FAIL_TO_PASS | failure | pass | pass |
| test_units::test_negative_minutes | PASS_TO_PASS | pass | pass | pass |
| test_units::test_whole_minutes | PASS_TO_PASS | pass | pass | pass |
| test_units::test_zero_minutes | PASS_TO_PASS | pass | pass | failure |

**Human review:** Check task ambiguity, test fairness, hard-coding and whether the patch fixes the root cause. Status is not independent attestation of the supplied artifacts.
