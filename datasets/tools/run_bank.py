"""Runs the Synthetic Site G question bank against the running CognifyAI API and records everything per question.

For each question it posts the query (with the pharmaceutical intent and incident where given), follows the SSE event
stream to the end, fetches the run detail, and reads the run's metered model calls from the database (tokens, the
application's cost, and a cost recomputed with DeepSeek's peak/off-peak price table). A budget guard stops the pass
before the next question when the recomputed spend of the project's runs would pass the limit.

Usage (backend venv, so asyncpg is available):
  python -X utf8 run_bank.py --project <uuid> --label pass1 --out <dir> [--only Q01,Q02] [--budget-usd 4.50]
The database URL is read from the DATABASE_URL environment variable (the backend's own setting) and never printed.
"""

import argparse
import asyncio
import json
import os
import threading
import time
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import asyncpg

API = "http://127.0.0.1:8000/api/v1"
BANK = Path(__file__).resolve().parents[1] / "questions" / "question_bank.json"
PRICES = {  # USD per 1M tokens, (off-peak, peak); DeepSeek's published price table as recorded on 2026-11-24
    "hit": (Decimal("0.003"), Decimal("0.006")),
    "miss": (Decimal("0.15"), Decimal("0.30")),
    "out": (Decimal("0.60"), Decimal("1.20")),
}
TERMINAL = ("answer_completed", "workflow_failed", "workflow_cancelled")


def is_peak(moment: datetime) -> bool:
    utc = moment.astimezone(UTC)
    return utc.weekday() < 5 and (1 <= utc.hour < 4 or 6 <= utc.hour < 10)


def call_cost(row: dict) -> Decimal:
    idx = 1 if is_peak(row["created_at"]) else 0
    prompt = row["prompt_tokens"] or 0
    hit = row["cached_prompt_tokens"] or 0
    out = row["completion_tokens"] or 0
    return (Decimal(hit) * PRICES["hit"][idx] + Decimal(max(prompt - hit, 0)) * PRICES["miss"][idx]
            + Decimal(out) * PRICES["out"][idx]) / Decimal(1_000_000)


def db_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise SystemExit("Set DATABASE_URL to the backend's database URL (it is read, never printed).")
    return url.replace("postgresql+asyncpg://", "postgresql://")


async def fetch_calls(query_ids: list[str]) -> list[dict]:
    conn = await asyncpg.connect(db_url())
    try:
        rows = await conn.fetch(
            "SELECT query_run_id::text AS query_run_id, component, provider, model, rung, attempt, outcome, "
            "failure_kind, prompt_tokens, completion_tokens, cached_prompt_tokens, reasoning_tokens, latency_ms, "
            "cost_usd, pricing_status, created_at FROM llm_calls WHERE query_run_id = ANY($1::uuid[]) "
            "ORDER BY created_at", query_ids)
        return [dict(r) for r in rows]
    finally:
        await conn.close()


def post(path: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, json.loads(r.read())


def get(path: str) -> dict:
    with urllib.request.urlopen(API + path, timeout=60) as r:
        return json.loads(r.read())


def request_body(item: dict) -> dict:
    body: dict = {"question": item["question"]}
    if item["intent"] != "procedure_question" or item.get("incident"):
        pharma: dict = {"intent": item["intent"]}
        if item.get("incident"):
            pharma["incident"] = item["incident"]
        body["pharma"] = pharma
    return body


def run_one(item: dict, project: str, label: str, out: Path, lock: threading.Lock, log: list) -> None:
    started = datetime.now(UTC)
    t0 = time.time()
    body = request_body(item)
    status, created = post(f"/projects/{project}/queries", body)
    qid = created["id"]
    events = []
    with urllib.request.urlopen(API + f"/queries/{qid}/events", timeout=700) as stream:
        current = None
        for raw in stream:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event:"):
                current = line[6:].strip()
            elif line.startswith("data:") and current:
                events.append({"t": round(time.time() - t0, 2), "event": current})
                if current in TERMINAL:
                    break
                current = None
    detail = get(f"/queries/{qid}")
    calls = asyncio.run(fetch_calls([qid]))
    computed = sum((call_cost(c) for c in calls), Decimal(0))
    app_cost = sum((Decimal(str(c["cost_usd"])) for c in calls if c["cost_usd"] is not None), Decimal(0))
    record = {
        "id": item["id"], "label": label, "category": item["category"], "intent": item["intent"],
        "question": item["question"], "incident": item.get("incident"), "request": body, "http_status": status,
        "query_id": qid, "started_at": started.isoformat(), "wall_seconds": round(time.time() - t0, 2),
        "events": events, "detail": detail,
        "llm_calls": [{**c, "created_at": c["created_at"].isoformat(),
                       "cost_usd": None if c["cost_usd"] is None else str(c["cost_usd"])} for c in calls],
        "cost_usd_app": str(app_cost), "cost_usd_computed": str(computed),
    }
    (out / f"{item['id']}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False, default=str),
                                            encoding="utf-8")
    disp = (detail.get("pharma") or {}).get("disposition")
    with lock:
        log.append({"id": item["id"], "query_id": qid, "status": detail.get("status"), "disposition": disp,
                    "seconds": record["wall_seconds"], "calls": len(calls), "cost": str(computed)})
        print(f"{label} {item['id']}: {detail.get('status')} / {disp} in {record['wall_seconds']} s, "
              f"{len(calls)} calls, USD {computed:.5f}", flush=True)


async def spend_so_far(project: str) -> Decimal:
    conn = await asyncpg.connect(db_url())
    try:
        rows = await conn.fetch(
            "SELECT c.prompt_tokens, c.completion_tokens, c.cached_prompt_tokens, c.created_at FROM llm_calls c "
            "JOIN query_runs q ON q.id = c.query_run_id WHERE q.project_id = $1::uuid", project)
        return sum((call_cost(dict(r)) for r in rows), Decimal(0))
    finally:
        await conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--budget-usd", type=Decimal, default=Decimal("4.50"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    bank = json.loads(BANK.read_text(encoding="utf-8"))["questions"]
    if args.only:
        wanted = set(args.only.split(","))
        bank = [q for q in bank if q["id"] in wanted]
    lock = threading.Lock()
    log: list = []
    pending = list(bank)
    active: list[threading.Thread] = []
    while pending or active:
        active = [t for t in active if t.is_alive()]
        while pending and len(active) < args.concurrency:
            spent = asyncio.run(spend_so_far(args.project))
            if spent + Decimal("0.05") > args.budget_usd:
                print(f"BUDGET STOP: project spend USD {spent:.4f} of {args.budget_usd}", flush=True)
                pending = []
                break
            item = pending.pop(0)
            t = threading.Thread(target=run_one, args=(item, args.project, args.label, out, lock, log))
            t.start()
            active.append(t)
            time.sleep(1.0)
        time.sleep(1.0)
    log.sort(key=lambda r: r["id"])
    (out / "_run_log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    total = asyncio.run(spend_so_far(args.project))
    print(f"done: {len(log)} runs; project spend so far USD {total:.5f}", flush=True)


if __name__ == "__main__":
    main()
