"""Plugin interfaces for test runners and scorecard checks.

A **runner** tells the collector how to run a test suite in the locked-down container and how to turn its
output into JUnit XML. A **check** reads Git and evidence after the built-in rubric and may add notes,
annotations and a stricter status to one of the five areas. Both can come from this package or from
another installed package through entry points:

    [project.entry-points."k11_eval.runners"]
    cargo = "my_package.k11:CARGO"            # a Runner, or a callable that returns one

    [project.entry-points."k11_eval.checks"]
    license-headers = "my_package.k11:LicenseHeaders"   # a Check instance or class

Third-party checks run only when the policy names them in "checks", so installing a package never changes
a verdict by itself. Built-in checks run whenever their evidence is present. A check can only make an area
stricter (PASS to NEEDS_REVIEW or FAIL, NEEDS_REVIEW to FAIL), never more lenient.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable


RUNNER_GROUP = "k11_eval.runners"
CHECK_GROUP = "k11_eval.checks"
AREA_IDS = ("python", "testing", "docker", "benchmark", "git")
STATUSES = ("PASS", "FAIL", "NEEDS_REVIEW")


@dataclass(frozen=True)
class Runner:
    """How to run one kind of test suite inside the container, with the repository at /case."""

    name: str
    script: str | None
    """POSIX sh script; the runner arguments arrive as "$@". None means the user supplies --test-command."""
    default_args: str = ""
    env: dict[str, str] = field(default_factory=dict)
    tmpfs: str = "/tmp"
    convert: Callable[[bytes, str], bytes] | None = None
    """Turn the script's stdout into JUnit XML bytes (given the suite name). None: stdout already is JUnit XML."""
    pytest_plugin: bool = False
    """True when the k11_order pytest plugin works, which order checks and timed runs need."""


@dataclass
class CheckContext:
    """What a check can read. Paths are trusted; Git objects and evidence are data, never executed."""

    repo: Path
    evidence: Path
    policy: dict[str, Any]
    commits: dict[str, str]
    changed: list[str]
    runs: dict[str, dict[str, Any]]
    areas: dict[str, dict[str, Any]]
    settings: dict[str, Any]
    """This check's entry in the policy's "check_settings", or {}."""
    inputs: dict[str, Path] = field(default_factory=dict)
    """Extra files given to the scorer, such as {"trace": Path} from --trace."""

    def read_file(self, phase: str, path: str) -> bytes | None:
        """A file's bytes at the base, reference or candidate commit, read from Git objects; None if absent."""
        from . import score

        try:
            return score.git(self.repo, "cat-file", "blob", f"{self.commits[phase]}:{path}")
        except Exception:  # noqa: BLE001 - missing path, or not a blob
            return None


@dataclass
class CheckResult:
    area: str
    status: str | None = None
    """None to leave the area alone, or FAIL / NEEDS_REVIEW to make it stricter."""
    notes: list[str] = field(default_factory=list)
    annotations: list[dict[str, Any]] = field(default_factory=list)
    secondary: list[str] = field(default_factory=list)
    """Short findings for the written verdict's Secondary sentence."""
    details: dict[str, Any] | None = None
    """Structured data stored under report["checks"][name]."""


class Check:
    """Base class for checks. Subclasses set name and implement run()."""

    name = "check"
    builtin = False

    def applies(self, context: CheckContext) -> bool:
        return True

    def run(self, context: CheckContext) -> CheckResult | None:  # pragma: no cover - interface
        raise NotImplementedError


_RUNNERS: dict[str, Runner] = {}
_CHECKS: dict[str, Check] = {}


def register_runner(runner: Runner) -> Runner:
    _RUNNERS[runner.name] = runner
    return runner


def register_check(check: Check | type[Check]) -> Check:
    instance = check() if isinstance(check, type) else check
    _CHECKS[instance.name] = instance
    return instance


def unregister_check(name: str) -> None:
    _CHECKS.pop(name, None)


def _load(group):
    loaded = {}
    try:
        found = entry_points(group=group)
    except TypeError:  # pragma: no cover - Python < 3.10 signature
        found = entry_points().get(group, [])
    for point in found:
        try:
            value = point.load()
            loaded[point.name] = value() if callable(value) and not isinstance(value, (Runner, Check)) else value
        except Exception as exc:  # noqa: BLE001 - a broken plugin must not break scoring
            loaded[point.name] = exc
    return loaded


def runners() -> dict[str, Runner]:
    """Built-in runners plus installed ones; built-ins win on a name clash."""
    found = {name: value for name, value in _load(RUNNER_GROUP).items() if isinstance(value, Runner)}
    return {**found, **_RUNNERS}


def checks() -> dict[str, Check]:
    """Built-in checks plus installed ones; built-ins win on a name clash. Broken plugins are left out."""
    found = {name: value for name, value in _load(CHECK_GROUP).items() if isinstance(value, Check)}
    return {**found, **_CHECKS}


def run_checks(context_args: dict[str, Any], enabled: list[str]) -> tuple[list[tuple[str, CheckResult]], list[str]]:
    """Run built-in checks and the enabled third-party ones. Returns (results, problems)."""
    available = checks()
    problems = [f"Check {name!r} is enabled in the policy but is not installed." for name in enabled
                if name not in available]
    results = []
    for name, check in sorted(available.items()):
        if not (check.builtin or name in enabled):
            continue
        settings = (context_args["policy"].get("check_settings") or {}).get(name) or {}
        context = CheckContext(**context_args, settings=settings)
        try:
            if not check.applies(context):
                continue
            result = check.run(context)
        except Exception as exc:  # noqa: BLE001 - report, do not crash the scorer
            problems.append(f"Check {name!r} failed: {type(exc).__name__}: {exc}")
            continue
        if result is None:
            continue
        if result.area not in AREA_IDS or result.status not in (None, "FAIL", "NEEDS_REVIEW"):
            problems.append(f"Check {name!r} returned an invalid area or status.")
            continue
        results.append((name, result))
    return results, problems
