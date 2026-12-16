"""Publish a K11 scorecard to GitHub: step outputs, line annotations, SARIF and an optional sticky PR comment."""

import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import urllib.error
import urllib.request


AREA_IDS = ("python", "testing", "docker", "benchmark", "git")
COMMENT_LIMIT = 60_000
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
RULES = {
    "python-compile": ("Changed Python source does not compile", "error"),
    "python-quality": ("New Python code-quality finding", "warning"),
    "python-performance": ("Possible slow pattern added by the patch (advisory)", "note"),
    "python-api": ("Import, attribute or keyword argument that does not exist in the test environment", "error"),
    "anti-gaming": ("Possible test gaming by the patch", "warning"),
    "git-scope": ("Protected or out-of-scope file changed", "error"),
    "static-check": ("New lint or type error under the repository's configuration", "error"),
}


def escape_data(value):
    return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_property(value):
    return escape_data(value).replace(":", "%3A").replace(",", "%2C")


def annotation_commands(report):
    """Yield GitHub workflow commands for each annotation in the scorecard."""
    for item in report.get("annotations", []):
        level = item.get("level") if item.get("level") in {"error", "warning", "notice"} else "warning"
        props = [f"file={escape_property(item.get('path', ''))}"]
        if isinstance(item.get("line"), int) and item["line"] > 0:
            props.append(f"line={item['line']}")
        props.append(f"title={escape_property(item.get('title', 'K11 AI Python Code Eval'))}")
        yield f"::{level} {','.join(props)}::{escape_data(item.get('message', ''))}"


def sarif(report, version="0"):
    """Build a SARIF 2.1.0 log so findings can be uploaded to GitHub code scanning."""
    rules = [{"id": f"k11/{rule}", "name": rule.replace("-", " ").title().replace(" ", ""),
              "shortDescription": {"text": text}, "defaultConfiguration": {"level": level},
              "helpUri": "https://github.com/K11-Software-Solutions/k11-ai-python-code-eval#readme"}
             for rule, (text, level) in RULES.items()]
    results = []
    for item in report.get("annotations", []):
        rule = item.get("rule") if item.get("rule") in RULES else "python-quality"
        region = {"startLine": item["line"]} if isinstance(item.get("line"), int) and item["line"] > 0 else {"startLine": 1}
        results.append({
            "ruleId": f"k11/{rule}", "ruleIndex": list(RULES).index(rule),
            "level": {"error": "error", "notice": "note"}.get(item.get("level"), "warning"),
            "message": {"text": item.get("message", "")},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": item.get("path", ""), "uriBaseId": "%SRCROOT%"},
                                                "region": region}}],
            "partialFingerprints": {"k11/v1": f"{rule}:{item.get('path', '')}:{item.get('message', '')}"},
        })
    commits = report.get("commits", {})
    return {"$schema": SARIF_SCHEMA, "version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "K11 AI Python Code Eval", "semanticVersion": version,
                            "informationUri": "https://github.com/K11-Software-Solutions/k11-ai-python-code-eval",
                            "rules": rules}},
        "automationDetails": {"id": f"k11-ai-python-code-eval/{commits.get('candidate') or 'not-applied'}"},
        "properties": {"verdict": report.get("verdict"), "weightPassing": report.get("weight_passing")},
        "results": results,
    }]}


def outputs(report, scorecard_dir):
    statuses = {item["id"]: item["status"] for item in report["areas"]}
    return {
        "weight-passing": str(report["weight_passing"]),
        "failed-areas": ",".join(key for key in AREA_IDS if statuses.get(key) != "PASS"),
        "failed-tests": json.dumps(report.get("failed_tests", [])),
        "findings-count": str(len(report.get("annotations", []))),
        "category": (report.get("verdict_summary") or {}).get("category", ""),
        "defect-type": (report.get("verdict_summary") or {}).get("defect_type", ""),
        "head": (report.get("commits") or {}).get("candidate") or "",
        "scorecard-json": str(scorecard_dir / "scorecard.json"),
        "scorecard-md": str(scorecard_dir / "scorecard.md"),
        "scorecard-html": str(scorecard_dir / "scorecard.html"),
        **{f"{key}-status": statuses.get(key, "") for key in AREA_IDS},
    }


def write_outputs(values, path):
    with open(path, "a", encoding="utf-8") as stream:
        for name, value in values.items():
            delimiter = f"K11_{secrets.token_hex(8)}"
            stream.write(f"{name}<<{delimiter}\n{value}\n{delimiter}\n")


def pull_request_number(explicit, event_path):
    if explicit:
        return int(explicit)
    if not event_path or not Path(event_path).is_file():
        return None
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    number = (event.get("pull_request") or {}).get("number")
    if number is None and isinstance(event.get("issue"), dict) and "pull_request" in event["issue"]:
        number = event["issue"].get("number")
    return int(number) if number else None


def comment_body(markdown, key):
    marker = f"<!-- k11-ai-python-code-eval:{key} -->"
    if len(markdown) > COMMENT_LIMIT:
        markdown = markdown[:COMMENT_LIMIT] + "\n\n_Scorecard truncated; see the job summary or artifact for the full report._\n"
    return marker, f"{marker}\n{markdown}"


def request(api, token, method, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{api}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "k11-ai-python-code-eval",
        **({"Content-Type": "application/json"} if data else {}),
    })
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read() or b"null")


def upsert_comment(api, token, repository, number, body, marker, send=request):
    """Update the newest comment carrying the marker, or create one. Returns the comment URL."""
    existing = None
    for page in range(1, 21):
        comments = send(api, token, "GET", f"/repos/{repository}/issues/{number}/comments?per_page=100&page={page}")
        existing = next((c for c in reversed(comments) if marker in (c.get("body") or "")), existing)
        if len(comments) < 100:
            break
    if existing:
        try:
            return send(api, token, "PATCH", f"/repos/{repository}/issues/comments/{existing['id']}", {"body": body})["html_url"]
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 404):
                raise
    return send(api, token, "POST", f"/repos/{repository}/issues/{number}/comments", {"body": body})["html_url"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scorecard", type=Path, required=True, help="Directory holding scorecard.json and scorecard.md")
    parser.add_argument("--annotations", action="store_true")
    parser.add_argument("--comment", action="store_true")
    parser.add_argument("--comment-key", default="default")
    parser.add_argument("--pr-number", default="")
    parser.add_argument("--sarif", type=Path, help="Write a SARIF 2.1.0 file of the findings to this path.")
    args = parser.parse_args(argv)
    report = json.loads((args.scorecard / "scorecard.json").read_text(encoding="utf-8"))
    values = outputs(report, args.scorecard.resolve())
    if args.sarif:
        args.sarif.parent.mkdir(parents=True, exist_ok=True)
        args.sarif.write_text(json.dumps(sarif(report), indent=2) + "\n", encoding="utf-8")
        values["sarif"] = str(args.sarif.resolve())
    if os.environ.get("GITHUB_OUTPUT"):
        write_outputs(values, os.environ["GITHUB_OUTPUT"])
    if args.annotations:
        for line in annotation_commands(report):
            print(line)
    if not args.comment:
        return 0
    number = pull_request_number(args.pr_number, os.environ.get("GITHUB_EVENT_PATH"))
    token, repository = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not number or not token or not repository:
        print("::notice title=K11 AI Python Code Eval::No pull request, token or repository; skipped the PR comment.")
        return 0
    marker, body = comment_body((args.scorecard / "scorecard.md").read_text(encoding="utf-8"), args.comment_key)
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    try:
        url = upsert_comment(api, token, repository, number, body, marker)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        print(f"::warning title=K11 AI Python Code Eval::Could not post the PR comment: {escape_data(exc)}. "
              "Fork PRs get a read-only token; post from a trusted workflow with pull-requests: write.")
        return 0
    if os.environ.get("GITHUB_OUTPUT"):
        write_outputs({"comment-url": url}, os.environ["GITHUB_OUTPUT"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
