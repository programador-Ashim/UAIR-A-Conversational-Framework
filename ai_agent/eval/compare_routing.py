"""Compare tool routing: Qwen3 alone vs Qwen3 + Clef-flash router.

Runs every question in routing_questions.json through the real agent (agent.ask) twice, once with
UAIR_ROUTER=qwen and once with UAIR_ROUTER=clef, and checks which tool answered first.

Needs: PostgreSQL (database/setup.sh), Ollama with qwen3:4b, and Clef-flash on SGLang (CLEF_URL).
  python -m ai_agent.eval.compare_routing                 # both modes, full agent
  python -m ai_agent.eval.compare_routing --clef-only     # only the router (no Ollama or PostgreSQL needed)
  python -m ai_agent.eval.compare_routing --modes qwen    # only the current behavior

Results: ai_agent/eval/results/<timestamp>/{rows.csv,summary.json}
How a run is scored: the first entry in tools_used is the route; no tool + a log-in answer counts as
needs_login; no tool otherwise counts as out_of_scope.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import time
from datetime import datetime
from pathlib import Path

from ai_agent import agent, clef_router

HERE = Path(__file__).resolve().parent


def _route_of(result: dict) -> str:
    tools = [t for t in result.get("tools_used", []) if t]
    if tools:
        return tools[0]
    if "log in" in result.get("answer", "").lower() or "authentication required" in result.get("data_note", "").lower():
        return clef_router.NEEDS_LOGIN
    return clef_router.OUT_OF_SCOPE


def _ok(item: dict, route: str | None) -> bool:
    return route == item["expected"] or route in item.get("also_ok", [])


def run_agent(item: dict, mode: str) -> dict:
    os.environ["UAIR_ROUTER"] = mode
    start = time.perf_counter()
    try:
        result = agent.ask(item["q"], item["banner_id"])
        route, err = _route_of(result), ""
    except Exception as exc:  # keep going; a crash counts as a miss
        result, route, err = {}, None, f"{type(exc).__name__}: {exc}"
    return {"route": route, "ms": round((time.perf_counter() - start) * 1000), "error": err,
            "note": result.get("data_note", "")}


def run_clef(item: dict) -> dict:
    d = clef_router.route(item["q"], authenticated=item["banner_id"] is not None)
    route = d["route"] if d["confidence"] >= clef_router.min_confidence() else None
    return {"route": route, "raw_route": d["route"], "confidence": d["confidence"], "ms": d["latency_ms"],
            "error": d["error"] or ""}


def summarize(rows: list[dict], key: str) -> dict:
    done = [r for r in rows if f"{key}_route" in r]
    if not done:
        return {}
    ms = [r[f"{key}_ms"] for r in done]
    return {"accuracy": round(sum(r[f"{key}_ok"] for r in done) / len(done), 3), "n": len(done),
            "median_ms": statistics.median(ms), "max_ms": max(ms),
            "errors": sum(1 for r in done if r[f"{key}_error"])}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", default=str(HERE / "routing_questions.json"))
    ap.add_argument("--modes", default="qwen,clef", help="comma list of agent modes: qwen, clef")
    ap.add_argument("--clef-only", action="store_true", help="only call the Clef router, not the agent")
    ap.add_argument("--ids", default="", help="comma list of question ids, e.g. R30,R31")
    args = ap.parse_args()

    items = json.loads(Path(args.questions).read_text(encoding="utf-8"))["questions"]
    if args.ids:
        wanted = set(args.ids.split(","))
        items = [i for i in items if i["id"] in wanted]
    modes = [] if args.clef_only else [m.strip() for m in args.modes.split(",") if m.strip()]

    rows = []
    for item in items:
        row = {"id": item["id"], "question": item["q"], "signed_in": bool(item["banner_id"]),
               "expected": item["expected"]}
        c = run_clef(item)
        row.update(router_route=c["route"], router_raw=c["raw_route"], router_conf=round(c["confidence"], 3),
                   router_ms=c["ms"], router_error=c["error"], router_ok=_ok(item, c["route"]))
        for mode in modes:
            r = run_agent(item, mode)
            row.update({f"{mode}_route": r["route"], f"{mode}_ms": r["ms"], f"{mode}_error": r["error"],
                        f"{mode}_ok": _ok(item, r["route"])})
        marks = " ".join(f"{k}={'OK ' if row[f'{k}_ok'] else 'MISS'}" for k in ["router", *modes])
        print(f"{item['id']}  {marks}  expected={item['expected']:<24} router={c['raw_route']} ({c['confidence']:.2f})")
        rows.append(row)

    summary = {k: summarize(rows, k) for k in ["router", *modes]}
    summary["min_confidence"] = clef_router.min_confidence()
    summary["clef_model"] = os.getenv("CLEF_MODEL", "Cloudflare/clef-flash")
    summary["qwen_model"] = agent.MODEL
    out = HERE / "results" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "rows.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=sorted({k for r in rows for k in r}, key=lambda k: list(rows[0]).index(k)
                                                     if k in rows[0] else 999))
        writer.writeheader()
        writer.writerows(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=2))
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
