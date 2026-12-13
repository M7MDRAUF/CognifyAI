"""Checks Synthetic Site G documents with the application's own header parser and Markdown extractor.

Usage (from any folder):
  <repository>/backend/.venv/Scripts/python.exe -X utf8 check_corpus.py [file.md ...]
With no file arguments it checks every document in ../documents and writes ../manifest.json.

For each file it reports the parsed metadata status and issues, the lifecycle status, and every Markdown section
that is longer than 3,000 characters (the design limit, so that a section is one chunk).
"""

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BACKEND = ROOT.parent / "backend"  # datasets/ sits at the repository root, next to backend/
sys.path.insert(0, str(BACKEND))

from app.integrations.parsers.textual import extract_markdown  # noqa: E402
from app.pharma.metadata import parse_controlled_header  # noqa: E402

SECTION_LIMIT = 3000
MARKING = "SYNTHETIC " + chr(0x2014) + " FOR RESEARCH AND EVALUATION ONLY"
HEADERLESS = {"LOG-SYN-CMP-691.md", "NOTE-SYN-CMP-695.md"}


def check(path: Path) -> dict:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    problems: list[str] = []
    if "\r" in text:
        problems.append("file has CR characters; use LF line endings")
    parsed = parse_controlled_header(text)
    meta = parsed.metadata
    blocks = extract_markdown(parsed.body.encode("utf-8"))
    long_sections = [
        {"chars": len(b.text), "start": b.text.strip().splitlines()[0][:80]}
        for b in blocks
        if len(b.text) > SECTION_LIMIT
    ]
    if long_sections:
        problems.append(f"{len(long_sections)} section(s) longer than {SECTION_LIMIT} characters")
    if MARKING not in parsed.body.splitlines() and MARKING not in [line.strip() for line in parsed.body.splitlines()]:
        problems.append("synthetic marking line missing")
    if path.name in HEADERLESS:
        if parsed.status.value != "missing":
            problems.append("designed as header-less but a header was parsed")
    elif parsed.status.value != "valid":
        problems.append("header is not valid: " + "; ".join(parsed.issues))
    if "###" in parsed.body:
        problems.append("uses ### headings (design rule: level 2 only)")
    words = len(parsed.body.split())
    return {
        "file": path.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "metadata_status": parsed.status.value,
        "issues": list(parsed.issues),
        "document_number": meta.document_number,
        "title": meta.title,
        "document_type": meta.document_type.value if meta.document_type else None,
        "revision": meta.revision,
        "effective_date": meta.effective_date.isoformat() if meta.effective_date else None,
        "lifecycle_status": meta.lifecycle_status.value,
        "supersedes": f"{meta.supersedes_number} rev {meta.supersedes_revision}" if meta.supersedes_number else None,
        "equipment": list(meta.equipment),
        "area": meta.area,
        "process": meta.process,
        "product_family": meta.product_family,
        "source_authority": meta.source_authority.value if meta.source_authority else None,
        "control_status": meta.control_status.value if meta.control_status else None,
        "sections": len(blocks),
        "words": words,
        "long_sections": long_sections,
        "problems": problems,
    }


def main() -> None:
    files = [Path(a) for a in sys.argv[1:]] or sorted((ROOT / "documents").glob("*.md"))
    results = [check(f) for f in files]
    for r in results:
        flag = "OK " if not r["problems"] else "BAD"
        print(f"{flag} {r['file']}: {r['metadata_status']}, {r['lifecycle_status']}, {r['sections']} sections, "
              f"{r['words']} words" + ("" if not r["problems"] else " -> " + " | ".join(r["problems"])))
    if not sys.argv[1:]:
        (ROOT / "manifest.json").write_text(json.dumps({"documents": results}, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")
        print(f"manifest written: {len(results)} documents")
    sys.exit(1 if any(r["problems"] for r in results) else 0)


if __name__ == "__main__":
    main()
