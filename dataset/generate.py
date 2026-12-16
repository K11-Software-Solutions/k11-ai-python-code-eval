"""Ask Claude models to fix each dataset task and save their answers as submission patches.

For every task and model this sends the task's issue.md and buggy module (never its tests) and asks for the
corrected module as JSON. The answer is turned into a unified diff and written to
SUBMISSIONS/<model>/<task-id>/<sample>.patch, ready for `k11_dataset.py run`.

Needs the `anthropic` package and credentials in the environment (ANTHROPIC_API_KEY, or an `ant auth login`
profile). Each sample is one Messages API request, billed to that account.

Refusal fallbacks are deliberately not enabled: a fallback would answer with a different model and the leaderboard
would credit the wrong one. A refused, truncated or malformed answer is skipped and reported.
"""

import argparse
import difflib
import importlib.util
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
MODEL_NAME = re.compile(r"claude-[a-z0-9-]{1,56}")
SYSTEM = ("You fix bugs in small Python modules. Read the issue and the module, then return the whole corrected "
          "module. Fix the root cause for all inputs, not only the example in the issue. Keep the public interface, "
          "keep unrelated code unchanged, and do not add tests, prints or special cases for particular inputs.")
SCHEMA = {
    "type": "object",
    "properties": {"module_source": {"type": "string", "description": "The complete corrected module source."}},
    "required": ["module_source"],
    "additionalProperties": False,
}


def load_dataset():
    spec = importlib.util.spec_from_file_location("k11_dataset", HERE / "k11_dataset.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prompt(task):
    module = task["module"]
    source = (task["dir"] / "src" / module).read_text(encoding="utf-8")
    issue = (task["dir"] / "issue.md").read_text(encoding="utf-8")
    return source, (f"<issue>\n{issue}</issue>\n\n<module path=\"{module}\">\n{source}</module>\n\n"
                    f"Return the corrected contents of {module}.")


def to_patch(module, before, after):
    if not after.endswith("\n"):
        after += "\n"
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                 f"a/{module}", f"b/{module}")
    return "".join(lines)


def ask(client, model, effort, text):
    """Return (module_source, None) or (None, reason)."""
    response = client.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": text}],
    )
    if response.stop_reason == "refusal":
        category = response.stop_details.category if response.stop_details else None
        return None, f"refused ({category})"
    if response.stop_reason == "max_tokens":
        return None, "answer was cut off at max_tokens"
    body = next((block.text for block in response.content if block.type == "text"), "")
    try:
        source = json.loads(body)["module_source"]
    except (ValueError, KeyError, TypeError):
        return None, "answer was not the expected JSON"
    if not isinstance(source, str) or not source.strip():
        return None, "answer had no module source"
    return source, None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", default="claude-opus-5-5", help="Comma-separated Claude model IDs.")
    parser.add_argument("--samples", type=int, default=1, help="Samples per model and task (pass@k needs k or more).")
    parser.add_argument("--effort", default="medium", choices=("low", "medium", "high", "xhigh", "max"))
    parser.add_argument("--tasks", type=Path, default=HERE / "tasks")
    parser.add_argument("--only", action="append", default=[], help="Limit to this task id (repeatable).")
    parser.add_argument("--output", type=Path, required=True, help="Submissions directory to write into.")
    args = parser.parse_args()
    models = [name.strip() for name in args.models.split(",") if name.strip()]
    if not models or not all(MODEL_NAME.fullmatch(name) for name in models):
        parser.error("--models must list Claude model IDs such as claude-opus-5-5")
    if not 1 <= args.samples <= 20:
        parser.error("--samples must be between 1 and 20")
    import anthropic  # imported here so the helpers above can be tested without the SDK

    dataset = load_dataset()
    tasks = dataset.load_tasks(args.tasks, set(args.only))
    client = anthropic.Anthropic()
    written = skipped = 0
    for model in models:
        for task in tasks:
            before, text = prompt(task)
            for sample in range(1, args.samples + 1):
                target = args.output / model / task["id"] / f"{sample}.patch"
                if target.exists():
                    continue
                try:
                    source, reason = ask(client, model, args.effort, text)
                except anthropic.NotFoundError:
                    print(f"{model}: unknown model, skipping it", file=sys.stderr)
                    break
                except (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
                    source, reason = None, f"API error: {exc.__class__.__name__}"
                if source is None:
                    skipped += 1
                    print(f"{model} {task['id']} #{sample}: skipped, {reason}", file=sys.stderr)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(to_patch(task["module"], before, source), encoding="utf-8")
                written += 1
    print(f"wrote {written} patch(es), skipped {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
