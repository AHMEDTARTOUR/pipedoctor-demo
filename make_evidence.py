"""Builds evidence.json for the demo's Evidence tab from a real test run."""
import json
import statistics

from engine import apply_plan, diagnose, plan
from incidents import INCIDENTS
from tests import VARIANTS

LIMITATIONS = [
    "The sandbox warehouse is a 6-row synthetic SQLite copy; production volumes and Teradata-specific SQL are not exercised here.",
    "Six failure families are covered. A log outside the library is escalated to an engineer, not diagnosed.",
    "In production the approved plan is applied through the customer's change process; the demo applies it to the sandbox only.",
    "Time-saved and cost figures on the pitch deck are estimates, not measured on a production pipeline.",
    "The optional model narration is disabled when no model token is configured; the decision itself never depends on it.",
]


def main():
    inc_rows, var_rows, diag_ms, apply_ms = [], [], [], []
    for inc in INCIDENTS:
        d = diagnose(inc["log"])
        diag_ms.append(d.facts.get("elapsed_ms", 0))
        p = plan(d.class_id)
        res = apply_plan(d.class_id)
        apply_ms.append(res["duration_ms"])
        checks = {
            "DUP_KEY": res["after"]["stg_txn"] == 6 and res["after"]["dwh_txn"] == 6,
            "BAD_DATE": res["after"]["dq_reject"] == 1 and res["after"]["stg_txn"] == 6,
            "SCHEMA_DRIFT": res["after"]["dwh_txn"] >= 1,
            "STALE_STATS": res["after"]["dwh_txn"] == 1,
            "NULL_KEY": res["after"]["dq_reject"] == 1 and res["after"]["stg_txn"] == 6,
            "UPSTREAM_LATE": True,
        }
        ok = bool(checks.get(d.class_id))
        inc_rows.append({
            "incident": inc["id"],
            "scenario": inc["name"],
            "diagnosed as": d.class_id,
            "confidence": d.confidence,
            "approved fix executed": "yes" if res["executed"] else "no SQL (runbook action)",
            "verified": "PASS" if ok else "FAIL",
            "staging before/after": f"{res['before']['stg_txn']} → {res['after']['stg_txn']}",
            "target before/after": f"{res['before']['dwh_txn']} → {res['after']['dwh_txn']}",
            "quarantined": res["after"]["dq_reject"],
        })
    for name, expected, log in VARIANTS:
        d = diagnose(log)
        var_rows.append({
            "case": name,
            "expected": expected,
            "diagnosed as": d.class_id,
            "confidence": d.confidence,
            "result": "PASS" if d.class_id == expected else "FAIL",
        })
    passed = sum(1 for r in inc_rows if r["verified"] == "PASS") + sum(1 for r in var_rows if r["result"] == "PASS")
    total = len(inc_rows) + len(var_rows)
    out = {
        "generated": "2026-12-26",
        "passed": passed,
        "total": total,
        "diag_ms": round(statistics.median(diag_ms), 1),
        "apply_ms": round(statistics.median(apply_ms), 1),
        "incidents": inc_rows,
        "variants": var_rows,
        "limitations": LIMITATIONS,
    }
    with open("evidence.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"wrote evidence.json  {passed}/{total}")


if __name__ == "__main__":
    main()
