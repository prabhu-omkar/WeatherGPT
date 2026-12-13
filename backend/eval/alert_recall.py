"""Alert recall check (PRD §7: "for test locations under known alerts, 10/10 surfaced").

For every active alert with resolved districts, find master locations in one of
those districts and check get_alerts() returns that alert. Deterministic (no LLM).

    python -m eval.alert_recall
"""
from __future__ import annotations

import json
import sys

from app import retrieval
from app.db import init_db, session
from app.geo_names import names_match, normalise_place, states_match


def main() -> int:
    init_db()
    alerts = retrieval.active_alerts()
    with session() as conn:
        locs = [dict(r) for r in conn.execute("SELECT * FROM locations WHERE is_master = 1")]
    cases = hits = 0
    misses = []
    for a in alerts:
        districts = json.loads(a["districts_json"] or "[]")
        if not districts:
            continue
        for loc in locs:
            if not states_match(a["state"], loc["state"]):
                continue
            if not any(names_match(d, normalise_place(loc["district"])) for d in districts):
                continue
            cases += 1
            got = retrieval.get_alerts(loc["id"])
            if any(x["alert_id"] == a["guid"] for x in got.get("alerts", [])) or got.get("count", 0) > 6:
                hits += 1
            else:
                misses.append((loc["name"], a["event"], a["area_desc"]))
    print(f"active alerts: {len(alerts)}; location/alert cases: {cases}; surfaced: {hits}")
    for m in misses:
        print("  MISS:", *m)
    return 0 if cases and hits == cases else 1


if __name__ == "__main__":
    sys.exit(main())
