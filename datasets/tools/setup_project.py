"""Creates the Synthetic Site G project in the running CognifyAI API, uploads the corpus and waits for indexing.

Usage: python -X utf8 setup_project.py [--name NAME]
Prints the project id and writes ../results/project.json (id, name, uploaded documents and their final status).
Uploading is idempotent per project name: an existing project with the same name is reused and only missing files
are uploaded.
"""

import argparse
import json
import mimetypes
import time
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:8000/api/v1"
ROOT = Path(__file__).resolve().parents[1]
NAME = "Synthetic Site G: OSD Building 3"
DESCRIPTION = ("Synthetic controlled documents for an oral solid dose plant (dispensing, granulation, compression, "
               "coating, packaging, utilities, quality system, QC). Built for the CognifyAI Synthetic Site G evaluation;"
               "research and evaluation only.")


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def upload(project_id: str, path: Path) -> dict:
    boundary = uuid.uuid4().hex
    ctype = mimetypes.guess_type(path.name)[0] or "text/markdown"
    if path.suffix == ".md":
        ctype = "text/markdown"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{API}/projects/{project_id}/documents", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=NAME)
    args = ap.parse_args()
    projects = call("GET", "/projects")
    project = next((p for p in projects if p["name"] == args.name), None)
    if project is None:
        project = call("POST", "/projects", {
            "name": args.name, "description": DESCRIPTION, "domain": "Pharmaceutical manufacturing (oral solid dose)",
            "objective": "Answer questions from the effective controlled documents with citations, and escalate decisions to qualified people.",
            "domain_profile": "pharma_manufacturing"})
        print("created project", project["id"])
    else:
        print("reusing project", project["id"])
    pid = project["id"]
    existing = {d["original_filename"] for d in call("GET", f"/projects/{pid}/documents")}
    files = sorted((ROOT / "documents").glob("*.md"))
    for f in files:
        if f.name in existing:
            continue
        doc = upload(pid, f)
        print("uploaded", f.name, doc.get("status"), flush=True)
        time.sleep(0.5)
    deadline = time.time() + 900
    while True:
        docs = call("GET", f"/projects/{pid}/documents")
        states = {d["original_filename"]: d["status"] for d in docs}
        waiting = [n for n, s in states.items() if s in ("uploaded", "processing")]
        if not waiting or time.time() > deadline:
            break
        print(f"waiting for {len(waiting)} documents...", flush=True)
        time.sleep(5)
    docs = call("GET", f"/projects/{pid}/documents")
    summary = [{"filename": d["original_filename"], "status": d["status"], "id": d["id"],
                "error": d.get("error_message"), "controlled_metadata": d.get("controlled_metadata")} for d in docs]
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / "project.json").write_text(json.dumps({"id": pid, "name": args.name, "documents": summary}, indent=2),
                                      encoding="utf-8")
    counts = {}
    for d in summary:
        counts[d["status"]] = counts.get(d["status"], 0) + 1
    print("project", pid, "documents", len(summary), counts)
    for d in summary:
        if d["status"] != "indexed":
            print("  NOT INDEXED:", d["filename"], d["status"], d["error"])


if __name__ == "__main__":
    main()
