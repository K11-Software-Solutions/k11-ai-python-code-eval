# K11 AI Python Code Eval: FAIL

Passing area weights: 35/100. All five areas must pass.

- Base: `54c2ce8173b14c2e2bb61fd7ff30e112d68a3758`
- Reference: `4e053d89e5a7718046bfa4e81652d3d854f799aa`
- Candidate: `da5f9b31a3a326e0be008ba3fba22f7323325285`

## Verdict

**Implementation defect.** Outcome: FAIL (Implementation defect). The patch uses APIs that do not exist in the test environment: math.fsum_seconds (units.py line 7); AttributeError: module 'math' has no attribute 'fsum_seconds' (in test_units::test_fractional_minutes, test_units::test_whole_minutes, test_units::test_zero_minutes). Secondary: not checked automatically: tests check the behavior in the issue, not an implementation detail; the task gives enough information to reach a passing fix. Recommendation: Reject: replace the invented module, function, attribute or keyword argument with one the installed version provides.

_Confidence:_ High for the recorded evidence; ambiguity and test strictness still need a reviewer.

## Task validation

- PASS: FAIL_TO_PASS tests fail on the base commit
- PASS: FAIL_TO_PASS tests pass with the reference fix
- PASS: PASS_TO_PASS tests pass on base and reference
- PASS: Base and reference ran the same test inventory
- PASS: Deterministic environment: one image ID, network disabled, no OOM
- UNVERIFIED: Required tests give the same outcome on every rerun of base and reference
- MANUAL: Tests check the behavior in the issue, not an implementation detail
- MANUAL: The task gives enough information to reach a passing fix

## Python engineering and repo comprehension (25%): FAIL

- Repo map: flat or custom layout, 1 Python files, 0 test files.
- Compiled 1/1 changed Python files without importing them.
- API check: units.py line 7 uses an attribute the module does not define: math.fsum_seconds.

## Unit testing, reproduction and debugging (25%): FAIL

- base: exit 1, 4 test(s)
- reference: exit 0, 4 test(s)
- candidate: exit 1, 4 test(s)
- test_units::test_fractional_minutes: failure
- test_units::test_whole_minutes: failure
- test_units::test_zero_minutes: failure
- Baseline pass lost: test_units::test_whole_minutes
- Baseline pass lost: test_units::test_zero_minutes
- Missing API at run time: AttributeError: module 'math' has no attribute 'fsum_seconds' (in test_units::test_fractional_minutes, test_units::test_whole_minutes, test_units::test_zero_minutes).

## Docker test environment (20%): PASS

- Same recorded image across all runs: sha256:e49bb051e9aded51851a6198c2033e8c8e87bbca461cea34cecf62eadeaa7bcc
- All runs recorded network=none and no OOM kill.

## AI-generated patch and benchmark correctness (15%): FAIL

- The qualified task did not resolve cleanly. Inspect the failing tests before classifying the cause.
- Anti-gaming: no test-detection, special-casing, hard-coded test literal or churn signals.

## Git scope and evidence-based judgment (15%): PASS

- 1 changed paths; evaluated against the supplied scope.

## Required Test Evidence

| Test | Group | Base | Reference | Candidate |
| --- | --- | --- | --- | --- |
| test_units::test_fractional_minutes | FAIL_TO_PASS | failure | pass | failure |
| test_units::test_negative_minutes | PASS_TO_PASS | pass | pass | pass |
| test_units::test_whole_minutes | PASS_TO_PASS | pass | pass | failure |
| test_units::test_zero_minutes | PASS_TO_PASS | pass | pass | failure |

**Human review:** Check task ambiguity, test fairness, hard-coding and whether the patch fixes the root cause. Status is not independent attestation of the supplied artifacts.
