"""Score many candidate patches for one benchmark task and report pass@k per model.

Each candidate is scored with the same five-area rubric as score.py. A sample counts as correct only when
its verdict is PASS, so scope violations and anti-gaming signals count against a model, not only failing tests.
"""

import argparse
import json
from math import comb
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import score


HERE = Path(__file__).resolve().parent
ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
MAX_CANDIDATES = 1000


require, EvidenceError = score.require, score.EvidenceError


def read_manifest(path):
    """Validate the maintainer-controlled list of candidates: id, model, and a full head SHA or a patch file.

    A patch path is relative to the manifest. collect.py applies it to the base commit and records the result in
    candidates/<id>/candidate.apply.json, which batch scoring reads.
    """
    data = score.read_json(path)
    require(type(data.get("version")) is int and data["version"] == 1, "Unsupported candidates manifest version")
    items = data.get("candidates")
    require(isinstance(items, list) and 0 < len(items) <= MAX_CANDIDATES,
            f"candidates must be a list of 1 to {MAX_CANDIDATES} entries")
    seen = set()
    for item in items:
        require(isinstance(item, dict), "Each candidate must be a JSON object")
        require(isinstance(item.get("id"), str) and re.fullmatch(ID_PATTERN, item["id"]),
                "Candidate id must be 1-64 letters, digits, dots, dashes or underscores")
        require(item["id"] not in seen, f"Duplicate candidate id: {item['id']}")
        seen.add(item["id"])
        require(isinstance(item.get("model"), str) and 0 < len(item["model"].strip()) <= 200,
                f"{item['id']}: model must be a nonempty string")
        if "patch" in item:
            require("head" not in item, f"{item['id']}: give head or patch, not both")
            require(isinstance(item["patch"], str) and item["patch"].strip(), f"{item['id']}: patch must be a file path")
            require((Path(path).parent / item["patch"]).is_file(), f"{item['id']}: patch file not found: {item['patch']}")
        else:
            require(isinstance(item.get("head"), str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", item["head"]),
                    f"{item['id']}: head must be a full lowercase commit SHA")
        if "trace" in item:
            require(isinstance(item["trace"], str) and item["trace"].strip(), f"{item['id']}: trace must be a file path")
            require((Path(path).parent / item["trace"]).is_file(), f"{item['id']}: trace file not found: {item['trace']}")
    return [{"id": item["id"], "model": item["model"].strip(),
             **({"patch": str(Path(path).parent / item["patch"])} if "patch" in item else {"head": item["head"]}),
             **({"trace": str(Path(path).parent / item["trace"])} if "trace" in item else {})}
            for item in items]


def pass_at_k(n, c, k):
    """Unbiased pass@k estimator (Chen et al., 2021): 1 - C(n-c, k) / C(n, k)."""
    if k > n:
        return None
    if n - c < k:
        return 1.0
    return 1.0 - comb(n - c, k) / comb(n, k)


def stage(evidence, candidate_id, destination):
    """Copy shared base/reference evidence and one candidate's evidence into a scorer-shaped directory."""
    destination.mkdir()
    sources = {f"{phase}.{ext}": evidence / f"{phase}.{ext}" for phase in ("base", "reference") for ext in ("json", "xml")}
    applied = evidence / "candidates" / candidate_id / "candidate.apply.json"
    if not (applied.is_file() and score.read_json(applied).get("applied") is False):
        sources.update({f"candidate.{ext}": evidence / "candidates" / candidate_id / f"candidate.{ext}"
                        for ext in ("json", "xml")})
    for name, source in sources.items():
        require(source.is_file() and not source.is_symlink(), f"Missing regular evidence file: {source.relative_to(evidence)}")
        shutil.copyfile(source, destination / name)
    # Extra runs (reruns, order checks, timed performance runs, static checks) travel with their phase.
    extras = [path for phase in ("base", "reference") for path in evidence.glob(f"{phase}.*-*.*")]
    extras += [*evidence.glob("base.*.json"), *evidence.glob("reference.*.json")]
    extras += list((evidence / "candidates" / candidate_id).glob("candidate.*.*"))
    for source in extras:
        if source.suffix in (".json", ".xml") and source.is_file() and not source.is_symlink() \
                and not (destination / source.name).exists():
            shutil.copyfile(source, destination / source.name)
    return destination


def evaluate_batch(repo, policy, evidence, base, reference, candidates, output, ks):
    results = []
    # Verify the collector's manifest once for the whole tree; staged copies are checked against it.
    _, _, _, _, options = score.read_policy(policy)
    provenance = score.verify_manifest(evidence, options["require_manifest"])
    with TemporaryDirectory(prefix="k11-batch-") as temp:
        for item in candidates:
            entry = {**item, "verdict": "ERROR", "weight_passing": 0, "resolved": False}
            entry.pop("patch", None)
            entry.pop("trace", None)
            try:
                staged = stage(evidence, item["id"], Path(temp) / item["id"])
                record = score.read_apply(staged)
                if record and not record["applied"]:
                    report = score.not_applied_report(repo, policy, staged, base, reference, record, provenance)
                    entry["error_class"] = "patch_did_not_apply"
                else:
                    head = item.get("head") or (record or {}).get("commit")
                    require(head, f"{item['id']}: no candidate.apply.json from the collector for this patch")
                    entry["head"] = head
                    report = score.evaluate(repo, policy, staged, base, reference, head, provenance, trace=item.get("trace"))
            except (ValueError, OSError, subprocess.SubprocessError, score.ET.ParseError) as exc:
                entry["error"] = str(exc)
                results.append(entry)
                continue
            target = output / item["id"]
            target.mkdir(parents=True, exist_ok=True)
            (target / "scorecard.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            (target / "scorecard.md").write_text(score.markdown(report), encoding="utf-8")
            (target / "scorecard.html").write_text(score.scorecard_html(report), encoding="utf-8")
            statuses = {area["id"]: area["status"] for area in report["areas"]}
            trace = score.trace_details(report)
            if trace:
                entry["trace_findings"] = {level: sum(f["severity"] == level for f in trace["findings"])
                                           for level in ("high", "medium")}
            entry.update(verdict=report["verdict"], weight_passing=report["weight_passing"],
                         resolved=statuses.get("testing") == "PASS", failed_tests=report["failed_tests"],
                         scorecard=f"{item['id']}/scorecard.md")
            results.append(entry)
    return summarize(results, ks, {"base": base, "reference": reference})


def summarize(results, ks, commits):
    """Group scored candidate entries by model and compute pass@k; entries may also come from outside score.py."""
    models = []
    for model in sorted({entry["model"] for entry in results}):
        group = [entry for entry in results if entry["model"] == model]
        n, correct = len(group), sum(entry["verdict"] == "PASS" for entry in group)
        models.append({
            "model": model, "n": n, "pass": correct,
            "fail": sum(entry["verdict"] == "FAIL" for entry in group),
            "needs_review": sum(entry["verdict"] == "NEEDS_REVIEW" for entry in group),
            "error": sum(entry["verdict"] == "ERROR" for entry in group),
            "not_applied": sum(entry.get("error_class") == "patch_did_not_apply" for entry in group),
            "resolved": sum(entry["resolved"] for entry in group),
            "pass_at_k": {str(k): pass_at_k(n, correct, k) for k in ks},
        })
    models.sort(key=lambda row: (-(row["pass_at_k"].get(str(ks[0])) or 0), row["model"]))
    unqualified = all(entry["verdict"] in ("NEEDS_REVIEW", "ERROR") for entry in results)
    return {"schema_version": 1, "commits": commits, "k": list(ks),
            "benchmark_note": "Every candidate is NEEDS_REVIEW or ERROR; check the base/reference evidence and harness first."
            if unqualified else "", "models": models, "candidates": results}


def markdown(summary):
    def esc(value):
        return re.sub(r"[&<>\\`*\[\]|~]", lambda m: f"&#{ord(m[0])};", str(value).replace("\n", " ").replace("\r", " "))

    def pct(value):
        return "n/a" if value is None else f"{value:.1%}"

    ks = summary["k"]
    lines = ["# K11 AI Python Code Eval: pass@k", "",
             f"- Base: `{summary['commits']['base']}`", f"- Reference: `{summary['commits']['reference']}`", "",
             "A sample is correct only when all five areas PASS. Resolved counts samples whose required tests pass, "
             "before scope and anti-gaming checks.", ""]
    if summary["benchmark_note"]:
        lines.extend([f"**{summary['benchmark_note']}**", ""])
    lines.extend(["## Leaderboard", "",
                  "| Model | n | PASS | FAIL | NEEDS_REVIEW | ERROR | Resolved | " + " | ".join(f"pass@{k}" for k in ks) + " |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | " + " | ".join("---:" for _ in ks) + " |"])
    for row in summary["models"]:
        lines.append(f"| {esc(row['model'])} | {row['n']} | {row['pass']} | {row['fail']} | {row['needs_review']} | "
                     f"{row['error']} | {row['resolved']} | " + " | ".join(pct(row["pass_at_k"][str(k)]) for k in ks) + " |")
    lines.extend(["", "## Candidates", "", "| Candidate | Model | Verdict | Weight | Detail |", "| --- | --- | --- | ---: | --- |"])
    for entry in summary["candidates"]:
        detail = esc(entry["error"]) if "error" in entry else f"[scorecard]({entry['scorecard']})"
        lines.append(f"| {esc(entry['id'])} | {esc(entry['model'])} | {entry['verdict']} | {entry['weight_passing']} | {detail} |")
    return "\n".join([*lines, ""])


def leaderboard_html(summary):
    """Render a self-contained HTML pass@k leaderboard linking to each candidate's HTML scorecard."""
    esc, ks = score.esc, summary["k"]

    def pk(value):
        if value is None:
            return '<span class="o-unverified">n/a</span>'
        return (f'<span class="pk"><span class="bar"><span style="width:{value * 100:.1f}%"></span></span>'
                f'{value:.1%}</span>')

    parts = ['<h1>K11 AI Python Code Eval: pass@k</h1>',
             '<p class="sub">A sample is correct only when all five areas PASS. Resolved counts samples whose required '
             'tests pass, before scope and anti-gaming checks.</p>',
             '<section class="hero"><div>' + "".join(f'<div>{esc(name.title())}: <code>{esc(sha)}</code></div>'
                                                  for name, sha in summary["commits"].items()) +
             f'</div><div><div class="big">{len(summary["candidates"])}</div><div class="sub" style="margin:0">'
             f'candidates across {len(summary["models"])} model(s)</div></div></section>']
    if summary["benchmark_note"]:
        parts.append(f'<div class="note">{esc(summary["benchmark_note"])}</div>')
    parts.append('<h2>Leaderboard</h2><table><tr><th>Model</th>' +
                 "".join(f'<th class="num">{label}</th>' for label in ("n", "PASS", "FAIL", "NEEDS_REVIEW", "ERROR", "Resolved")) +
                 "".join(f"<th>pass@{k}</th>" for k in ks) + '</tr>')
    for row in summary["models"]:
        parts.append(f'<tr><td>{esc(row["model"])}</td>' +
                     "".join(f'<td class="num">{row[key]}</td>' for key in ("n", "pass", "fail", "needs_review", "error", "resolved")) +
                     "".join(f'<td>{pk(row["pass_at_k"][str(k)])}</td>' for k in ks) + '</tr>')
    parts.append('</table><h2>Candidates</h2><table><tr><th>Candidate</th><th>Model</th><th>Verdict</th>'
                 '<th class="num">Weight</th><th>Detail</th></tr>')
    for entry in summary["candidates"]:
        if "error" in entry:
            detail = esc(entry["error"])
        else:
            detail = f'<a href="{esc(entry["id"])}/scorecard.html">scorecard</a>'
            if entry.get("failed_tests"):
                detail += " &middot; failed: " + ", ".join(f"<code>{esc(test)}</code>" for test in entry["failed_tests"])
        parts.append(f'<tr><td><code>{esc(entry["id"])}</code></td><td>{esc(entry["model"])}</td>'
                     f'<td><span class="badge {esc(entry["verdict"])}">{esc(entry["verdict"])}</span></td>'
                     f'<td class="num">{entry["weight_passing"]}</td><td>{detail}</td></tr>')
    parts.append('</table>')
    return score.html_page("K11 pass@k leaderboard", "".join(parts))


def parse_ks(text):
    values = sorted({int(part) for part in text.split(",") if part.strip()})
    require(values and all(0 < value <= MAX_CANDIDATES for value in values), "--k must list positive integers")
    return values


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("repo", "policy", "evidence", "candidates", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--k", default="1,5,10", help="Comma-separated k values for pass@k.")
    args = parser.parse_args(argv)
    try:
        ks = parse_ks(args.k)
        candidates = read_manifest(args.candidates)
        args.output.mkdir(parents=True, exist_ok=True)
        summary = evaluate_batch(args.repo, args.policy, args.evidence, args.base, args.reference, candidates,
                                 args.output, ks)
        (args.output / "pass-at-k.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        (args.output / "pass-at-k.md").write_text(markdown(summary), encoding="utf-8")
        (args.output / "pass-at-k.html").write_text(leaderboard_html(summary), encoding="utf-8")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"K11 batch scoring failed: {exc}", file=sys.stderr)
        return 2
    print(args.output / "pass-at-k.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
