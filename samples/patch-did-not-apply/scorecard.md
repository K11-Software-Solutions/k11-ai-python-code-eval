# K11 AI Python Code Eval: FAIL

Passing area weights: 20/100. All five areas must pass.

- Base: `3f5456df2cd03f35e22abd864c69bdbb52298f3f`
- Reference: `506dcc66470be063bd2ae8529f6e0629ab7b1921`
- Candidate: none (patch did not apply)
- Evidence: verified against the collector manifest (7 files, sha256 `bcce5e32a46c`)

## Verdict

**Patch did not apply.** Outcome: FAIL (Patch did not apply). The candidate patch did not apply to the base commit: error: patch failed: units.py:1 error: units.py: patch does not apply. Secondary: patch sha256 b21b5776e053295c65811e72ec954c3d3d84df5c5f2a747c1f70b6d08e17ebe7. Recommendation: Reject: regenerate the patch against the exact base commit.

_Confidence:_ High: git apply is deterministic for a given patch and base tree.

## Task validation

- PASS: FAIL_TO_PASS tests fail on the base commit
- PASS: FAIL_TO_PASS tests pass with the reference fix
- PASS: PASS_TO_PASS tests pass on base and reference
- PASS: Base and reference ran the same test inventory
- PASS: Deterministic environment: one image ID, network disabled, no OOM
- UNVERIFIED: Required tests give the same outcome on every rerun of base and reference
- MANUAL: Tests check the behavior in the issue, not an implementation detail
- MANUAL: The task gives enough information to reach a passing fix

## Python engineering and repo comprehension (25%): NEEDS_REVIEW

- Not evaluated: the candidate patch did not apply, so there is no candidate commit to test.

## Unit testing, reproduction and debugging (25%): NEEDS_REVIEW

- Not evaluated: the candidate patch did not apply, so there is no candidate commit to test.

## Docker test environment (20%): PASS

- Base and reference evidence is consistent.

## AI-generated patch and benchmark correctness (15%): FAIL

- No candidate was produced, so the task is not resolved.

## Git scope and evidence-based judgment (15%): FAIL

- The candidate patch did not apply to the base commit: error: patch failed: units.py:1 error: units.py: patch does not apply

## Required Test Evidence

| Test | Group | Base | Reference | Candidate |
| --- | --- | --- | --- | --- |
| test_units::test_fractional_minutes | FAIL_TO_PASS | failure | pass | unverified |
| test_units::test_negative_minutes | PASS_TO_PASS | pass | pass | unverified |
| test_units::test_whole_minutes | PASS_TO_PASS | pass | pass | unverified |
| test_units::test_zero_minutes | PASS_TO_PASS | pass | pass | unverified |

**Human review:** Check that the patch was generated against the base commit given to the model.
