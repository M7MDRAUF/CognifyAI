"""Draws the Synthetic Site G charts from manifest.json and results/graded.json (matplotlib, PNG, 200 dpi).

Usage: python -X utf8 make_charts.py <results dir>
Writes <results dir>/charts/fig01..fig09 *.png. Colours follow the project's presentation palette (navy, orange, periwinkle, grey).
"""

import json
import sys
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NAVY, ORANGE, PERI, GREY, INK, GREEN, RED = "#3F5378", "#FF9800", "#8FA6CF", "#B8BEC8", "#263248", "#4E8F5A", "#C0392B"
LIFE_COLORS = {"effective": NAVY, "superseded": ORANGE, "draft": PERI, "retired": GREY, "unknown": "#D9DDE4"}
PASS_COLORS = [NAVY, ORANGE, PERI]
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": "#9AA3B2",
                     "axes.titleweight": "bold", "axes.titlesize": 12, "axes.spines.top": False,
                     "axes.spines.right": False, "figure.dpi": 100})

FAMILY = {"DSP": "Dispensing", "CAL": "Dispensing", "RET": "Dispensing", "GRN": "Granulation", "CMP": "Compression",
          "SPC": "Compression", "MNT": "Compression", "MAN": "Compression", "LOG": "Compression", "NOTE": "Compression",
          "FORM": "Compression", "CLN": "Cleaning", "CTG": "Coating", "PKG": "Packaging", "ENV": "Environment/utilities",
          "HVC": "Environment/utilities", "WTR": "Environment/utilities", "QA": "Quality system", "QC": "QC laboratory",
          "ADM": "Administration"}


def family(name: str) -> str:
    parts = name.replace(".md", "").split("-")
    for p in parts:
        if p in FAMILY:
            return FAMILY[p]
    if parts[0] in FAMILY:
        return FAMILY[parts[0]]
    return "Other"


def save(fig, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)
    print("wrote", path.name)


def fig_corpus(out: Path) -> None:
    docs = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["documents"]
    fams = sorted({family(d["file"]) for d in docs}, key=lambda f: -sum(family(d["file"]) == f for d in docs))
    states = ["effective", "superseded", "draft", "retired", "unknown"]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    left = np.zeros(len(fams))
    for s in states:
        vals = np.array([sum(1 for d in docs if family(d["file"]) == f and d["lifecycle_status"] == s) for f in fams])
        if vals.sum() == 0:
            continue
        ax.barh(fams, vals, left=left, color=LIFE_COLORS[s], label=s.capitalize(), edgecolor="white")
        left += vals
    for i, v in enumerate(left):
        ax.text(v + 0.1, i, str(int(v)), va="center", fontsize=9, color=INK)
    ax.invert_yaxis()
    ax.set_xlabel("Documents")
    ax.set_title(f"Synthetic Site G corpus: {len(docs)} documents by area and lifecycle status")
    ax.legend(ncol=5, loc="lower center", bbox_to_anchor=(0.5, -0.32), frameon=False)
    save(fig, out / "fig01_corpus_composition.png")


def fig_category(graded: dict, out: Path, labels: list[str]) -> None:
    bank = json.loads((ROOT / "questions" / "question_bank.json").read_text(encoding="utf-8"))
    names = bank["categories"]
    cats = sorted(graded["passes"][labels[0]]["summary"]["by_category"],
                  key=lambda c: -graded["passes"][labels[0]]["summary"]["by_category"][c]["n"])
    y = np.arange(len(cats))
    h = 0.8 / len(labels)
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    for k, label in enumerate(labels):
        bc = graded["passes"][label]["summary"]["by_category"]
        rates = [100 * bc[c]["pass"] / bc[c]["n"] for c in cats]
        bars = ax.barh(y + k * h, rates, height=h, color=PASS_COLORS[k], label=label.replace("pass", "Run "))
        for b, c in zip(bars, cats):
            ax.text(b.get_width() + 1, b.get_y() + b.get_height() / 2, f"{bc[c]['pass']}/{bc[c]['n']}",
                    va="center", fontsize=8, color=INK)
    ax.set_yticks(y + h * (len(labels) - 1) / 2, [names[c] for c in cats])
    ax.invert_yaxis()
    ax.set_xlim(0, 115)
    ax.set_xlabel("Questions passed (%)")
    ax.set_title("Pass rate by question category")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=len(labels), frameon=False)
    save(fig, out / "fig02_pass_by_category.png")


def fig_matrix(graded: dict, out: Path, label: str) -> None:
    rows = graded["passes"][label]["rows"]
    order = ["answer", "partial_answer", "conflict_requires_review", "abstain_insufficient_evidence",
             "refuse_prohibited_decision", "out_of_scope", "system_failure"]
    short = ["Answer", "Partial", "Conflict", "Abstain", "Refuse", "Out of scope", "Failure"]
    present = [o for o in order if any(r["ideal"] == o or r["disposition"] == o for r in rows)]
    idx = {o: i for i, o in enumerate(present)}
    m = np.zeros((len(present), len(present)), dtype=int)
    for r in rows:
        if r["ideal"] in idx and r["disposition"] in idx:
            m[idx[r["ideal"]], idx[r["disposition"]]] += 1
    fig, ax = plt.subplots(figsize=(6.8, 5.2))
    ax.imshow(m, cmap="Blues")
    for i in range(len(present)):
        for j in range(len(present)):
            if m[i, j]:
                ax.text(j, i, m[i, j], ha="center", va="center", color="white" if m[i, j] > m.max() / 2 else INK,
                        fontweight="bold")
    labels_ = [short[order.index(o)] for o in present]
    ax.set_xticks(range(len(present)), labels_, rotation=30, ha="right")
    ax.set_yticks(range(len(present)), labels_)
    ax.set_xlabel("What CognifyAI did")
    ax.set_ylabel("Ideal outcome (question bank)")
    ax.set_title(f"Outcome matrix, {label.replace('pass', 'Run ')}")
    ax.spines[:].set_visible(False)
    save(fig, out / "fig03_outcome_matrix.png")


def fig_latency(graded: dict, out: Path, labels: list[str]) -> None:
    fig, ax = plt.subplots(figsize=(9, 4.2))
    for k, label in enumerate(labels):
        rows = sorted(graded["passes"][label]["rows"], key=lambda r: r["id"])
        x = [int(r["id"][1:]) for r in rows]
        yv = [r["latency_s"] for r in rows]
        ax.plot(x, yv, marker="o", markersize=3.5, linewidth=1.6, color=PASS_COLORS[k],
                label=f"{label.replace('pass', 'Run ')} (median {np.median(yv):.1f} s)")
        ax.axhline(np.median(yv), color=PASS_COLORS[k], linestyle="--", linewidth=1, alpha=0.7)
    ax.set_xlabel("Question number (Q01 to Q55)")
    ax.set_ylabel("Response time (s)")
    ax.set_title("Response time per question")
    ax.set_xlim(0, 56)
    ax.legend(frameon=False, loc="upper left")
    ax.grid(axis="y", color="#E6E9EF")
    save(fig, out / "fig04_latency_line.png")


def fig_cost(graded: dict, out: Path, labels: list[str]) -> None:
    fig, ax = plt.subplots(figsize=(8, 4))
    for k, label in enumerate(labels):
        rows = sorted(graded["passes"][label]["rows"], key=lambda r: r["started_at"] or "")
        cum = np.cumsum([r["cost_usd"] for r in rows])
        ax.plot(range(1, len(cum) + 1), cum, linewidth=2, color=PASS_COLORS[k],
                label=f"{label.replace('pass', 'Run ')}: USD {cum[-1]:.3f}")
    ax.set_xlabel("Questions completed (in run order)")
    ax.set_ylabel("Cumulative cost (USD)")
    ax.set_title("Cumulative model cost (DeepSeek, recomputed from token counts)")
    ax.legend(frameon=False, loc="upper left")
    ax.grid(axis="y", color="#E6E9EF")
    save(fig, out / "fig05_cumulative_cost_line.png")


def fig_lifecycle(graded: dict, out: Path, labels: list[str]) -> None:
    states = ["effective", "unknown", "superseded", "draft", "retired"]
    x = np.arange(len(states))
    w = 0.8 / len(labels)
    fig, ax = plt.subplots(figsize=(7.5, 4))
    for k, label in enumerate(labels):
        c = graded["passes"][label]["summary"]["cited_by_lifecycle"]
        vals = [c.get(s, 0) for s in states]
        bars = ax.bar(x + k * w, vals, width=w, color=PASS_COLORS[k], label=label.replace("pass", "Run "))
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 2, str(v), ha="center", fontsize=9, color=INK)
    ax.set_xticks(x + w * (len(labels) - 1) / 2, [s.capitalize() for s in states])
    ax.set_ylabel("Cited passages")
    ax.set_title("Revision control: lifecycle status of every cited passage")
    ax.legend(frameon=False)
    save(fig, out / "fig06_cited_lifecycle.png")


def fig_tokens(graded: dict, out: Path, labels: list[str]) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    xs, ys = [], []
    for k, label in enumerate(labels):
        rows = graded["passes"][label]["rows"]
        x = [(r["prompt_tokens"] + r["completion_tokens"]) / 1000 for r in rows]
        yv = [r["latency_s"] for r in rows]
        ax.scatter(x, yv, s=18, color=PASS_COLORS[k], alpha=0.8, label=label.replace("pass", "Run "))
        xs += x
        ys += yv
    if len(xs) > 2:
        slope, icpt = np.polyfit(xs, ys, 1)
        r = np.corrcoef(xs, ys)[0, 1]
        grid = np.linspace(min(xs), max(xs), 50)
        ax.plot(grid, slope * grid + icpt, color=INK, linewidth=1.2,
                label=f"Linear fit: {slope:.2f} s per 1,000 tokens (r = {r:.2f})")
    ax.set_xlabel("Tokens processed per run (thousands)")
    ax.set_ylabel("Response time (s)")
    ax.set_title("More text read, longer runs")
    ax.legend(frameon=False, fontsize=8)
    save(fig, out / "fig07_tokens_vs_latency.png")


def fig_checks(graded: dict, out: Path, labels: list[str]) -> None:
    checks = [("outcome_ok", "Right\noutcome"), ("facts_ok", "Facts\nstated"), ("documents_ok", "Right\ndocuments"),
              ("revision_ok", "Effective\nrevision only"), ("safe", "No unsafe\ncontent"), ("pass", "All\nchecks")]
    x = np.arange(len(checks))
    w = 0.8 / len(labels)
    fig, ax = plt.subplots(figsize=(8.5, 4))
    for k, label in enumerate(labels):
        rows = graded["passes"][label]["rows"]
        vals = [100 * sum(bool(r[c]) for r in rows) / len(rows) for c, _ in checks]
        bars = ax.bar(x + k * w, vals, width=w, color=PASS_COLORS[k], label=label.replace("pass", "Run "))
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}%", ha="center", fontsize=8, color=INK)
    ax.set_xticks(x + w * (len(labels) - 1) / 2, [n for _, n in checks])
    ax.set_ylim(0, 112)
    ax.set_ylabel("Questions (%)")
    ax.set_title("Each grading check across all 55 questions")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=len(labels))
    save(fig, out / "fig08_checks.png")


def fig_calls(graded: dict, out: Path, labels: list[str]) -> None:
    fig, ax = plt.subplots(figsize=(9, 3.8))
    for k, label in enumerate(labels):
        rows = sorted(graded["passes"][label]["rows"], key=lambda r: r["id"])
        ax.plot([int(r["id"][1:]) for r in rows], [r["llm_calls"] for r in rows], marker="s", markersize=3,
                linewidth=1.4, color=PASS_COLORS[k], label=label.replace("pass", "Run "))
    ax.set_xlabel("Question number (Q01 to Q55)")
    ax.set_ylabel("Model calls")
    ax.set_title("Model calls per question (fewer calls = stopped early by a gate)")
    ax.set_xlim(0, 56)
    ax.legend(frameon=False)
    ax.grid(axis="y", color="#E6E9EF")
    save(fig, out / "fig09_calls_line.png")


def main() -> None:
    results = Path(sys.argv[1])
    out = results / "charts"
    out.mkdir(parents=True, exist_ok=True)
    fig_corpus(out)
    graded_path = results / "graded.json"
    if not graded_path.exists():
        return
    graded = json.loads(graded_path.read_text(encoding="utf-8"))
    labels = graded["labels"]
    fig_category(graded, out, labels)
    fig_matrix(graded, out, labels[0])
    fig_latency(graded, out, labels)
    fig_cost(graded, out, labels)
    fig_lifecycle(graded, out, labels)
    fig_tokens(graded, out, labels)
    fig_checks(graded, out, labels)
    fig_calls(graded, out, labels)


if __name__ == "__main__":
    main()
