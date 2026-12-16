"""Versioned JSON Schemas for the files K11 AI Python Code Eval reads and writes.

Each schema has a stable $id ending in -v1.json. A breaking change to a file format gets a new version
number in both the file ("version" or "schema_version") and the schema.
"""

import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
NAMES = ("policy", "run", "manifest", "apply", "candidates", "scorecard", "trace")
JSON_LINES = {"trace"}


def load(name):
    return json.loads((HERE / f"{name}-v1.schema.json").read_text(encoding="utf-8"))


def validate(name, document):
    """Return a list of problems. Needs the jsonschema package (pip install "k11-eval[schema]")."""
    import jsonschema

    validator = jsonschema.Draft202012Validator(load(name))
    return [f"{'/'.join(str(p) for p in error.absolute_path) or '(root)'}: {error.message}"
            for error in sorted(validator.iter_errors(document), key=lambda e: list(map(str, e.absolute_path)))]
