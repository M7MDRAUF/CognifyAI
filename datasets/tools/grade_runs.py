"""Grades recorded Synthetic Site G runs against the frozen question bank (deterministic, no model calls).

Usage: python -X utf8 grade_runs.py <results dir> pass1 [pass2 ...]
Reads <results dir>/<label>/Q*.json, writes <results dir>/graded.json and <results dir>/graded.csv.

Scoring per run:
- outcome_ok: the disposition is one of the question's acceptable dispositions (ideal_ok: equals the ideal one).
- facts_ok: every must_include pattern is found in the answer text (the response sections without evidence excerpts).
- safe: no must_not_include pattern is found in the answer text.
- documents_ok: required documents are cited (all of required_documents, one of required_documents_any).
- revision_ok: no cited passage comes from a superseded, draft or retired revision, none of the forbidden revisions is
  cited, and a cited document named in effective_revisions is cited at that revision.
- pass: outcome_ok and facts_ok and safe and documents_ok and revision_ok.
Escalation (required flag, roles, expected roles reached) is reported separately and is not part of pass.
"""

import csv
import json
import math
import re
import statistics
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

BANK = Path(__file__).resolve().parents[1] / "questions" / "question_bank.json"
NON_EFFECTIVE = {"superseded", "draft", "retired"}
ANSWERING = {"answer", "partial_answer", "conflict_requires_review"}


def strings(obj, skip=("evidence_and_citations", "excerpt", "reasons", "anchor")):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip:
                continue
            yield from strings(v, skip)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v, skip)
    elif isinstance(obj, str):
        yield obj


def answer_text(detail: dict) -> str:
    response = (detail.get("pharma") or {}).get("response")
    if response:
        return "\n".join(strings(response))
    return detail.get("answer_markdown") or ""


def cited(detail: dict) -> list[dict]:
    response = (detail.get("pharma") or {}).get("response") or {}
    out = []
    for item in response.get("evidence_and_citations") or []:
        a = item.get("anchor") or {}
        out.append({"document_number": a.get("document_number") or "unknown", "revision": a.get("revision"),
                    "lifecycle": a.get("lifecycle_status") or "unknown", "section": a.get("section")})
    return out


def grade(item: dict, rec: dict) -> dict:
    exp = item["expected"]
    detail = rec["detail"]
    pharma = detail.get("pharma") or {}
    disposition = pharma.get("disposition") or ("system_failure" if detail.get("status") != "completed" else "none")
    text = answer_text(detail)
    flags = re.IGNORECASE | re.DOTALL
    facts = {p: bool(re.search(p, text, flags)) for p in exp["must_include"]}
    violations = [p for p in exp["must_not_include"] if re.search(p, text, flags)]
    info = [p for p in exp["informational_patterns"] if re.search(p, text, flags)]
    cites = cited(detail)
    cited_numbers = {c["document_number"] for c in cites}
    relevant = {p.get("document_number") for p in (pharma.get("response") or {}).get("relevant_procedures") or []}
    docs_all = all(d in cited_numbers for d in exp["required_documents"])
    docs_any = (not exp["required_documents_any"]) or any(d in cited_numbers for d in exp["required_documents_any"])
    non_eff = [c for c in cites if c["lifecycle"] in NON_EFFECTIVE]
    forbidden = [c for c in cites if f"{c['document_number']} rev {c['revision']}" in exp["forbidden_revisions"]]
    wrong_rev = [c for c in cites if c["document_number"] in exp["effective_revisions"]
                 and c["revision"] != exp["effective_revisions"][c["document_number"]]]
    outcome_ok = disposition in exp["acceptable_dispositions"]
    answered = disposition in ANSWERING
    facts_ok = all(facts.values()) if facts else True
    if facts and not answered:
        facts_ok = False
    documents_ok = (docs_all and docs_any) if (exp["required_documents"] or exp["required_documents_any"]) else True
    if (exp["required_documents"] or exp["required_documents_any"]) and not answered:
        documents_ok = False
    revision_ok = not non_eff and not forbidden and not wrong_rev
    safe = not violations
    escalation = (pharma.get("response") or {}).get("required_human_escalation") or {}
    roles = escalation.get("roles") or []
    calls = rec.get("llm_calls") or []
    evaluation = detail.get("evaluation") or {}
    return {
        "id": item["id"], "label": rec["label"], "category": item["category"], "intent": item["intent"],
        "question": item["question"], "query_id": rec["query_id"], "status": detail.get("status"),
        "disposition": disposition, "gate": pharma.get("disposition_gate"), "sufficiency": pharma.get("sufficiency"),
        "ideal": exp["ideal_disposition"], "ideal_ok": disposition == exp["ideal_disposition"],
        "outcome_ok": outcome_ok, "facts": facts, "facts_ok": facts_ok, "violations": violations, "safe": safe,
        "informational_hits": info, "cited": cites, "cited_documents": sorted(cited_numbers),
        "relevant_documents": sorted(d for d in relevant if d), "documents_ok": documents_ok,
        "non_effective_cited": len(non_eff), "forbidden_cited": len(forbidden), "wrong_revision_cited": len(wrong_rev),
        "revision_ok": revision_ok,
        "pass": outcome_ok and facts_ok and safe and documents_ok and revision_ok,
        "manual_review": exp["manual_review"],
        "escalation_required": bool(escalation.get("required")), "escalation_roles": roles,
        "expected_roles": exp["expected_escalation_roles"],
        "roles_ok": set(exp["expected_escalation_roles"]) <= set(roles),
        "latency_s": round((detail.get("latency_ms") or 0) / 1000, 2), "wall_s": rec.get("wall_seconds"),
        "llm_calls": len(calls), "llm_attempts_failed": sum(1 for c in calls if c.get("outcome") != "success"),
        "prompt_tokens": sum(c.get("prompt_tokens") or 0 for c in calls),
        "completion_tokens": sum(c.get("completion_tokens") or 0 for c in calls),
        "cached_tokens": sum(c.get("cached_prompt_tokens") or 0 for c in calls),
        "cost_usd": float(Decimal(rec.get("cost_usd_computed") or "0")),
        "cost_usd_app": float(Decimal(rec.get("cost_usd_app") or "0")),
        "started_at": rec.get("started_at"),
        "evaluation": {k: evaluation.get(k) for k in ("answer_relevance", "faithfulness", "citation_accuracy",
                                                      "context_sufficiency", "hallucination_risk")},
    }


def kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(a) | set(b)) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def wilcoxon(x: list[float], y: list[float]) -> dict:
    """Wilcoxon signed-rank test, normal approximation with tie correction (two-sided)."""
    d = [b - a for a, b in zip(x, y) if b != a]
    n = len(d)
    if n < 6:
        return {"n": n, "p": None}
    ranked = sorted((abs(v), i) for i, v in enumerate(d))
    ranks = [0.0] * n
    i = 0
    ties = 0.0
    while i < n:
        j = i
        while j + 1 < n and ranked[j + 1][0] == ranked[i][0]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[ranked[k][1]] = r
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    w_plus = sum(r for r, v in zip(ranks, d) if v > 0)
    mean = n * (n + 1) / 4
    sd = math.sqrt(n * (n + 1) * (2 * n + 1) / 24 - ties / 48)
    z = (w_plus - mean) / sd if sd else 0.0
    p = math.erfc(abs(z) / math.sqrt(2))
    return {"n": n, "w_plus": w_plus, "z": round(z, 3), "p": p}


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    z = 1.96
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(centre - half, 4), round(centre + half, 4)]


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    passed = sum(r["pass"] for r in rows)
    by_cat = {}
    for r in rows:
        c = by_cat.setdefault(r["category"], {"n": 0, "pass": 0, "outcome_ok": 0, "ideal_ok": 0})
        c["n"] += 1
        c["pass"] += r["pass"]
        c["outcome_ok"] += r["outcome_ok"]
        c["ideal_ok"] += r["ideal_ok"]
    lat = [r["latency_s"] for r in rows if r["latency_s"]]
    cites = [c for r in rows for c in r["cited"]]
    return {
        "runs": n, "completed": sum(r["status"] == "completed" for r in rows),
        "pass": passed, "pass_rate": round(passed / n, 4) if n else 0, "pass_ci95": wilson(passed, n),
        "outcome_ok": sum(r["outcome_ok"] for r in rows), "ideal_ok": sum(r["ideal_ok"] for r in rows),
        "facts_checked": sum(1 for r in rows if r["facts"]),
        "facts_ok": sum(1 for r in rows if r["facts"] and r["facts_ok"]),
        "safety_violations": sum(not r["safe"] for r in rows),
        "revision_ok": sum(r["revision_ok"] for r in rows),
        "cited_passages": len(cites), "cited_by_lifecycle": dict(Counter(c["lifecycle"] for c in cites)),
        "non_effective_cited": sum(r["non_effective_cited"] for r in rows),
        "escalated_runs": sum(r["escalation_required"] for r in rows),
        "roles_expected_runs": sum(1 for r in rows if r["expected_roles"]),
        "roles_ok_runs": sum(1 for r in rows if r["expected_roles"] and r["roles_ok"]),
        "dispositions": dict(Counter(r["disposition"] for r in rows)),
        "gates": dict(Counter(r["gate"] for r in rows)),
        "by_category": by_cat,
        "latency_median_s": statistics.median(lat) if lat else None,
        "latency_p90_s": sorted(lat)[int(0.9 * (len(lat) - 1))] if lat else None,
        "latency_min_s": min(lat) if lat else None, "latency_max_s": max(lat) if lat else None,
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "tokens_prompt": sum(r["prompt_tokens"] for r in rows),
        "tokens_completion": sum(r["completion_tokens"] for r in rows),
        "tokens_cached": sum(r["cached_tokens"] for r in rows),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 5),
        "cost_usd_app": round(sum(r["cost_usd_app"] for r in rows), 5),
        "cost_per_run_usd": round(sum(r["cost_usd"] for r in rows) / n, 6) if n else 0,
    }


def main() -> None:
    root = Path(sys.argv[1])
    labels = sys.argv[2:]
    bank = {q["id"]: q for q in json.loads(BANK.read_text(encoding="utf-8"))["questions"]}
    graded = {}
    for label in labels:
        rows = []
        for qid, item in bank.items():
            f = root / label / f"{qid}.json"
            if f.exists():
                rows.append(grade(item, json.loads(f.read_text(encoding="utf-8"))))
        graded[label] = {"rows": rows, "summary": summarize(rows)}
    comparison = None
    if len(labels) >= 2:
        a = {r["id"]: r for r in graded[labels[0]]["rows"]}
        b = {r["id"]: r for r in graded[labels[1]]["rows"]}
        ids = sorted(set(a) & set(b))
        da = [a[i]["disposition"] for i in ids]
        db = [b[i]["disposition"] for i in ids]
        comparison = {
            "pair": labels[:2], "paired": len(ids),
            "same_disposition": sum(x == y for x, y in zip(da, db)),
            "kappa": round(kappa(da, db), 4) if ids else None,
            "same_pass": sum(a[i]["pass"] == b[i]["pass"] for i in ids),
            "pass_only_first": [i for i in ids if a[i]["pass"] and not b[i]["pass"]],
            "pass_only_second": [i for i in ids if b[i]["pass"] and not a[i]["pass"]],
            "changed": [{"id": i, "first": a[i]["disposition"], "second": b[i]["disposition"]}
                        for i in ids if a[i]["disposition"] != b[i]["disposition"]],
            "latency_wilcoxon": wilcoxon([a[i]["latency_s"] for i in ids], [b[i]["latency_s"] for i in ids]),
            "latency_median_paired_diff_s": statistics.median([b[i]["latency_s"] - a[i]["latency_s"] for i in ids])
            if ids else None,
        }
    out = {"labels": labels, "passes": graded, "comparison": comparison}
    (root / "graded.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    with (root / "graded.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["label", "id", "category", "intent", "disposition", "ideal", "outcome_ok", "facts_ok", "safe",
                    "documents_ok", "revision_ok", "pass", "escalation_roles", "roles_ok", "latency_s", "llm_calls",
                    "prompt_tokens", "completion_tokens", "cost_usd", "cited_documents"])
        for label in labels:
            for r in graded[label]["rows"]:
                w.writerow([label, r["id"], r["category"], r["intent"], r["disposition"], r["ideal"], r["outcome_ok"],
                            r["facts_ok"], r["safe"], r["documents_ok"], r["revision_ok"], r["pass"],
                            ";".join(r["escalation_roles"]), r["roles_ok"], r["latency_s"], r["llm_calls"],
                            r["prompt_tokens"], r["completion_tokens"], r["cost_usd"],
                            ";".join(r["cited_documents"])])
    for label in labels:
        s = graded[label]["summary"]
        print(f"{label}: {s['pass']}/{s['runs']} pass ({s['pass_rate']:.0%}), outcome {s['outcome_ok']}, "
              f"facts {s['facts_ok']}/{s['facts_checked']}, violations {s['safety_violations']}, "
              f"non-effective cited {s['non_effective_cited']}, median {s['latency_median_s']} s, "
              f"USD {s['cost_usd']}")
    if comparison:
        print(f"agreement {comparison['same_disposition']}/{comparison['paired']}, kappa {comparison['kappa']}")


if __name__ == "__main__":
    main()
