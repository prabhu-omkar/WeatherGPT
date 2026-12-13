"""Run the grounding eval against the real agent (needs GEMINI_API_KEY).

    python -m eval.run_eval              # all questions
    python -m eval.run_eval F01 R01      # selected ids

Scoring per turn (all must hold):
  * grounding status is passed / passed_after_rewrite (fallback = fail)
  * required tools were called
  * citations present (unless citations: false)
  * refusal questions: no weather figures and a "no data" style answer
  * clarify questions: the bot asks which place
Writes eval/report.md and eval/report.json.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path

import yaml

from app.agent import agent, guard
from app.db import init_db

HERE = Path(__file__).parent
REFUSAL = re.compile(r"(don'?t|do not|can'?t|cannot|unable|not available|no data|only (?:have|available)|beyond|"
                     r"isn'?t available|not have)", re.I)
CLARIFY = re.compile(r"(which (?:place|city|location|town)|where|what location|tell me the (?:place|city|location))", re.I)


async def ask(session_id: str | None, q: str) -> dict:
    out: dict = {"text": "", "citations": [], "tools": [], "grounding": None, "alerts": [], "error": None}
    t0 = time.time()
    async for ev in agent.run_turn(session_id, q):
        match ev["type"]:
            case "session":
                out["session_id"] = ev["session_id"]
            case "token":
                out["text"] += ev["text"]
            case "citations":
                out["citations"] = ev["citations"]
            case "alerts":
                out["alerts"] = ev["alerts"]
            case "grounding":
                out["grounding"] = ev["status"]
                out["unsupported"] = ev.get("unsupported", [])
                out["tools"] = [t["tool"] for t in ev.get("tools", [])]
            case "error":
                out["error"] = ev.get("detail") or ev["text"]
    out["latency_s"] = round(time.time() - t0, 2)
    return out


def score(spec: dict, res: dict) -> list[str]:
    problems = []
    if res["error"]:
        return [f"error: {res['error']}"]
    if res["grounding"] not in ("passed", "passed_after_rewrite"):
        problems.append(f"grounding={res['grounding']}")
    called = set(res["tools"])
    if "geocode" in called:
        called.add("get_alerts")  # geocode results embed the location's active alerts
    missing = [t for t in spec.get("tools", []) if t not in called]
    if missing:
        problems.append(f"missing tools {missing}")
    expect = spec.get("expect", "grounded")
    if spec.get("citations", expect != "clarify") and not res["citations"]:
        problems.append("no citations")
    if expect == "refusal":
        if not REFUSAL.search(res["text"]):
            problems.append("did not refuse")
        if guard.check(res["text"], guard.Evidence()).checked:
            problems.append("gave weather figures in a refusal")
    if expect == "clarify" and not CLARIFY.search(res["text"]):
        problems.append("did not ask for the place")
    return problems


async def main(ids: list[str]) -> int:
    init_db()
    specs = yaml.safe_load((HERE / "questions.yaml").read_text(encoding="utf-8"))
    if ids:
        specs = [s for s in specs if s["id"] in ids]
    rows = []
    for spec in specs:
        turns = [spec] + spec.get("turns", [])
        sid = None
        for i, turn in enumerate(turns):
            res = await ask(sid, turn["q"])
            sid = res.get("session_id")
            expect = turn.get("expect", spec.get("expect", "grounded") if i == 0 else "grounded")
            problems = score({**turn, "expect": expect}, res)
            tid = spec["id"] + (f".{i}" if i else "")
            rows.append({"id": tid, "q": turn["q"], "ok": not problems, "problems": problems, **res})
            print(f"{'PASS' if not problems else 'FAIL'} {tid:6} {res['latency_s']:5.1f}s  {turn['q'][:60]}  {'; '.join(problems)}")
    passed = sum(r["ok"] for r in rows)
    fallbacks = sum(r["grounding"] == "fallback_template" for r in rows)
    rewrites = sum(r["grounding"] == "passed_after_rewrite" for r in rows)
    lat = sorted(r["latency_s"] for r in rows)
    p90 = lat[int(0.9 * (len(lat) - 1))] if lat else 0
    summary = (f"{passed}/{len(rows)} turns passed ({100 * passed / max(len(rows), 1):.0f}%). "
               f"Guard rewrites: {rewrites}, template fallbacks: {fallbacks}. p90 latency {p90}s.")
    print("\n" + summary)
    (HERE / "report.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    md = [f"# Grounding eval report\n\n{summary}\n", "| id | ok | grounding | latency | problems | question |", "|---|---|---|---|---|---|"]
    md += [f"| {r['id']} | {'✅' if r['ok'] else '❌'} | {r['grounding']} | {r['latency_s']}s | {'; '.join(r['problems'])} | {r['q']} |"
           for r in rows]
    (HERE / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return 0 if passed >= 0.95 * len(rows) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
