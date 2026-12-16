"""The k11-eval command: one entry point for collecting, scoring and reporting.

    k11-eval collect ...     trusted Docker evidence (see k11-eval collect --help)
    k11-eval score ...       five-area scorecard for one candidate
    k11-eval batch ...       pass@k for many candidates
    k11-eval publish ...     GitHub outputs, annotations, PR comment and SARIF
    k11-eval judge ...       advisory Claude review (needs the "judge" extra)
    k11-eval schema NAME     print a JSON Schema (policy, run, manifest, apply, candidates, scorecard, trace)
    k11-eval validate NAME FILE   check a file against its schema (needs the "schema" extra)
    k11-eval plugins         list installed runners and checks
    k11-eval version
"""

import importlib
import json
from pathlib import Path
import sys

from . import __version__, plugins, schemas


COMMANDS = ("collect", "score", "batch", "publish", "judge")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    command, rest = args[0], args[1:]
    if command in COMMANDS:
        module = importlib.import_module(f"k11_eval.{command}")
        sys.argv = [f"k11-eval {command}", *rest]
        return module.main(rest)
    if command == "version":
        print(__version__)
        return 0
    if command == "schema" and len(rest) == 1:
        if rest[0] not in schemas.NAMES:
            print(f"Unknown schema {rest[0]!r}; choose from {', '.join(schemas.NAMES)}", file=sys.stderr)
            return 2
        print(json.dumps(schemas.load(rest[0]), indent=2))
        return 0
    if command == "validate" and len(rest) == 2:
        try:
            text = Path(rest[1]).read_text(encoding="utf-8")
            if rest[0] in schemas.JSON_LINES:
                problems = [f"line {number}: {problem}" for number, line in enumerate(text.splitlines(), 1)
                            if line.strip() for problem in schemas.validate(rest[0], json.loads(line))]
            else:
                problems = schemas.validate(rest[0], json.loads(text))
        except (OSError, ValueError, ImportError, KeyError) as exc:
            print(f"Could not validate: {exc}", file=sys.stderr)
            return 2
        for problem in problems:
            print(problem)
        print("valid" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    if command == "plugins":
        importlib.import_module("k11_eval.collect")  # registers the built-in runners
        for name, runner in sorted(plugins.runners().items()):
            print(f"runner  {name}")
        for name, check in sorted(plugins.checks().items()):
            print(f"check   {name}{' (built-in)' if check.builtin else ''}")
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
