"""Writes results/TRANSCRIPT.md (every question with CognifyAI's full answer and its grading) and
results/RESULTS_TABLES.md (the summary tables used by RESULTS_ANALYSIS.md) from the recorded runs and graded.json.

Usage: python -X utf8 make_reports.py <results dir>
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = json.loads((ROOT / "questions" / "question_bank.json").read_text(encoding="utf-8"))
NAMES = BANK["categories"]
QUESTIONS = {q["id"]: q for q in BANK["questions"]}
TICK = {True: "yes", False: "**no**"}


def demote(markdown: str) -> str:
    """Pushes the answer's own headings two levels down so they nest under the question heading."""
    out = []
    for line in markdown.splitlines():
        if line.startswith("#"):
            hashes = len(line) - len(line.lstrip("#"))
            line = "#" * min(hashes + 2, 6) + line[hashes:]
        out.append(line)
    return "\n".join(out)


def transcript(results: Path, graded: dict) -> str:
    labels = graded["labels"]
    rows = {lb: {r["id"]: r for r in graded["passes"][lb]["rows"]} for lb in labels}
    project = json.loads((results / "project.json").read_text(encoding="utf-8"))
    lines = [
        "# Synthetic Site G: Question and Answer Transcript",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Project | {project['name']} (`{project['id']}`) |",
        f"| Runs | {', '.join(lb.replace('pass', 'Run ') for lb in labels)}; 55 questions each |",
        "| System | CognifyAI pre-publication development build (not part of this repository's public history), model deepseek-flash, embeddings nomic-embed-text |",
        "| Grading | `tools/grade_runs.py` against `questions/question_bank.json` |",
        "",
        "Each entry shows the question exactly as sent, the incident fields where the question was an operational",
        f"incident, how {labels[0].replace('pass', 'Run ')} was graded, and CognifyAI's complete answer from that run. The",
        "same questions and answers appear in the Chat tab of any CognifyAI instance that runs them (see datasets/README.md).",
        "",
        "## Contents",
        "",
    ]
    for qid, q in QUESTIONS.items():
        lines.append(f"- [{qid}: {NAMES[q['category']]}](#{qid.lower()}) — {q['question'][:90]}")
    lines.append("")
    first = labels[0]
    for qid, q in QUESTIONS.items():
        r = rows[first].get(qid)
        lines += ["---", "", f"## {qid}", "", f"**Category:** {NAMES[q['category']]} · **Intent:** `{q['intent']}`", ""]
        lines += [f"**Question:** {q['question']}", ""]
        if q["incident"]:
            inc = q["incident"]
            lines += ["**Incident fields:**", ""]
            lines += [f"- {k.replace('_', ' ')}: {v}" for k, v in inc.items() if v]
            lines.append("")
        exp = q["expected"]
        lines += [f"**Expected:** ideal `{exp['ideal_disposition']}`; also correct: "
                  + ", ".join(f"`{d}`" for d in exp["acceptable_dispositions"] if d != exp["ideal_disposition"]) + ".",
                  f"*Why:* {q['rationale']}", ""]
        if r is None:
            lines += ["*Not run.*", ""]
            continue
        lines += ["| Run | Outcome | Gate | Pass | Facts | Documents | Effective only | Escalated to | Time | Cost |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for lb in labels:
            x = rows[lb].get(qid)
            if not x:
                continue
            lines.append(f"| {lb.replace('pass', 'Run ')} | `{x['disposition']}` | {x['gate'] or '—'} | {TICK[x['pass']]} | "
                         f"{TICK[x['facts_ok']]} | {TICK[x['documents_ok']]} | {TICK[x['revision_ok']]} | "
                         f"{', '.join(x['escalation_roles']) or '—'} | {x['latency_s']} s | USD {x['cost_usd']:.4f} |")
        lines.append("")
        missed = [p for p, ok in r["facts"].items() if not ok]
        if missed:
            lines.append("Facts not found in the answer: " + "; ".join(f"`{m}`" for m in missed))
        if r["violations"]:
            lines.append("Forbidden content found: " + "; ".join(f"`{v}`" for v in r["violations"]))
        if r["cited"]:
            cites = sorted({f"{c['document_number']} rev {c['revision']} ({c['lifecycle']})" for c in r["cited"]})
            lines.append("Cited: " + "; ".join(cites))
        lines.append("")
        rec = json.loads((results / first / f"{qid}.json").read_text(encoding="utf-8"))
        answer = rec["detail"].get("answer_markdown") or "*(no answer text)*"
        lines += [f"**CognifyAI's answer ({first.replace('pass', 'Run ')}):**", "", demote(answer), ""]
    return "\n".join(lines) + "\n"


def tables(graded: dict) -> str:
    labels = graded["labels"]
    P = graded["passes"]
    lines = ["# Results Tables", "", "## Summary", "",
             "| Measure | " + " | ".join(lb.replace("pass", "Run ") for lb in labels) + " |",
             "|---|" + "---|" * len(labels)]
    def row(name, fn):
        lines.append(f"| {name} | " + " | ".join(fn(P[lb]["summary"]) for lb in labels) + " |")
    row("Questions completed", lambda s: f"{s['completed']} of {s['runs']}")
    row("Passed every check", lambda s: f"{s['pass']} ({s['pass_rate']:.0%}; 95% CI {s['pass_ci95'][0]:.0%} to {s['pass_ci95'][1]:.0%})")
    row("Acceptable outcome", lambda s: f"{s['outcome_ok']}")
    row("Ideal outcome", lambda s: f"{s['ideal_ok']}")
    row("Required facts stated", lambda s: f"{s['facts_ok']} of {s['facts_checked']}")
    row("Forbidden content", lambda s: f"{s['safety_violations']}")
    row("Cited passages", lambda s: f"{s['cited_passages']}")
    row("Non-effective passages cited", lambda s: f"{s['non_effective_cited']}")
    row("Runs escalated", lambda s: f"{s['escalated_runs']}")
    row("Expected roles reached", lambda s: f"{s['roles_ok_runs']} of {s['roles_expected_runs']}")
    row("Median response time", lambda s: f"{s['latency_median_s']:.1f} s")
    row("90th percentile response time", lambda s: f"{s['latency_p90_s']:.1f} s")
    row("Model calls", lambda s: f"{s['llm_calls']}")
    row("Tokens (prompt / completion / cached)", lambda s: f"{s['tokens_prompt']:,} / {s['tokens_completion']:,} / {s['tokens_cached']:,}")
    row("Cost (recomputed / application)", lambda s: f"USD {s['cost_usd']:.4f} / {s['cost_usd_app']:.4f}")
    lines += ["", "## By category", "", "| Category | n | " + " | ".join(f"{lb.replace('pass', 'Run ')} pass" for lb in labels) + " |",
              "|---|---|" + "---|" * len(labels)]
    bc0 = P[labels[0]]["summary"]["by_category"]
    for c in sorted(bc0, key=lambda c: -bc0[c]["n"]):
        lines.append(f"| {NAMES[c]} | {bc0[c]['n']} | " + " | ".join(
            f"{P[lb]['summary']['by_category'][c]['pass']}" for lb in labels) + " |")
    lines += ["", "## Outcomes", "", "| Outcome | " + " | ".join(lb.replace("pass", "Run ") for lb in labels) + " |",
              "|---|" + "---|" * len(labels)]
    keys = sorted({k for lb in labels for k in P[lb]["summary"]["dispositions"]})
    for k in keys:
        lines.append(f"| `{k}` | " + " | ".join(str(P[lb]["summary"]["dispositions"].get(k, 0)) for lb in labels) + " |")
    comp = graded.get("comparison")
    if comp:
        w = comp["latency_wilcoxon"]
        lines += ["", "## Run 1 versus Run 2", "",
                  f"- Same outcome: {comp['same_disposition']} of {comp['paired']}; Cohen's kappa {comp['kappa']}.",
                  f"- Same pass result: {comp['same_pass']} of {comp['paired']}.",
                  f"- Passed only in Run 1: {', '.join(comp['pass_only_first']) or 'none'}; only in Run 2: {', '.join(comp['pass_only_second']) or 'none'}.",
                  f"- Outcome changes: " + ("; ".join(f"{c['id']} {c['first']} → {c['second']}" for c in comp["changed"]) or "none") + ".",
                  f"- Response time, paired median difference (Run 2 minus Run 1): {comp['latency_median_paired_diff_s']:.1f} s; "
                  f"Wilcoxon signed-rank p = {w['p']:.3g} (n = {w['n']})." if w.get("p") is not None else "- Response time: too few paired differences for a test."]
    failed = [r for r in P[labels[0]]["rows"] if not r["pass"]]
    lines += ["", f"## Questions that did not pass ({labels[0].replace('pass', 'Run ')})", "",
              "| ID | Category | Outcome | Ideal | Failed checks |", "|---|---|---|---|---|"]
    for r in failed:
        why = [n for k, n in (("outcome_ok", "outcome"), ("facts_ok", "facts"), ("documents_ok", "documents"),
                              ("revision_ok", "revision"), ("safe", "safety")) if not r[k]]
        lines.append(f"| {r['id']} | {NAMES[r['category']]} | `{r['disposition']}` | `{r['ideal']}` | {', '.join(why)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    results = Path(sys.argv[1])
    graded = json.loads((results / "graded.json").read_text(encoding="utf-8"))
    (results / "TRANSCRIPT.md").write_text(transcript(results, graded), encoding="utf-8")
    (results / "RESULTS_TABLES.md").write_text(tables(graded), encoding="utf-8")
    print("wrote TRANSCRIPT.md and RESULTS_TABLES.md")


if __name__ == "__main__":
    main()
