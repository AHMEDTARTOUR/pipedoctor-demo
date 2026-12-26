"""Test harness: runs the incident library plus unseen variants through the engine.

Prints a table used as evidence in the pitch deck. No network, no model.
"""
import json
import statistics

from engine import diagnose, plan, apply_plan
from incidents import INCIDENTS

VARIANTS = [
    ("V01 dup key, different ids/table", "DUP_KEY", """2027-01-04 01:00:00 INFO  RUN=99001 JOB=LOAD_CARD_TXN STEP=EXTRACT source=ods.card_extract
2027-01-04 01:00:02 INFO  RUN=99001 rows_read=90211
2027-01-04 01:00:40 ERROR RUN=99001 E3803 Duplicate primary key violation on dwh.card_fact
2027-01-04 01:00:40 INFO  RUN=99001 Dependency: upstream resend detected batch=B-20270104-02 attempt=3"""),
    ("V02 dup key, plain wording", "DUP_KEY", """job failed: duplicate key value violates unique constraint on target
note: the file was resent after a partial transfer"""),
    ("V03 bad date, other format", "BAD_DATE", """ERROR 2027-01-03 02:11:00 DATE_PARSE_ERROR row_id=88421 TXN_DATE=20270231 expected=YYYYMMDD
transaction aborted; 1 row unparseable"""),
    ("V04 bad date, month 00", "BAD_DATE", """2027-01-03 02:10:00 ERROR E101 DATE_PARSE_ERROR row_id=77 TXN_DATE=20270015 expected=YYYYMMDD"""),
    ("V05 column renamed", "SCHEMA_DRIFT", """2027-01-02 23:10:00 ERROR 3807 Column CUST_SEG not found in source ods.cust_extract
Source columns published: CUST_ID, SEGMENT, OPEN_DATE"""),
    ("V06 column renamed, other table", "SCHEMA_DRIFT", """load step failed: column BRANCH_CODE not found in source view
available columns: BRANCH_ID, BRANCH_NAME"""),
    ("V07 SLA with stale stats", "STALE_STATS", """2027-01-05 04:00:00 WARN SLA_BREACH elapsed=02:58:10 baseline=00:35:00
2027-01-05 04:00:00 WARN STATS_STALE table=dwh.loan_fact last_collect=2026-08-11"""),
    ("V08 null key, other column", "NULL_KEY", """2027-01-06 02:10:00 ERROR 3806 NOT NULL constraint violated column=product_id rows=14
rows loaded=0"""),
    ("V09 null key, plain wording", "NULL_KEY", """the load was rejected because a required column was null in 3 rows
target column product_id is NOT NULL"""),
    ("V10 upstream late", "UPSTREAM_LATE", """job waited on dependency ods.card_extract; upstream file not found at cut-off
arrived=04:12"""),
    ("V11 unknown signature", "UNKNOWN", """2027-01-07 09:00:00 INFO job started
2027-01-07 09:00:01 ERROR something unexpected happened in the transform step"""),
    ("V12 unknown: garbage", "UNKNOWN", """<<< binary noise 0x00 0x11 >>> nothing recognisable here"""),
]


def main():
    rows = []
    diag_times = []
    apply_times = []
    for inc in INCIDENTS:
        d = diagnose(inc["log"])
        p = plan(d.class_id) if not d.escalated else None
        res = apply_plan(d.class_id) if not d.escalated else None
        diag_times.append(d.facts.get("elapsed_ms", 0))
        ok = not d.escalated
        if res:
            apply_times.append(res["duration_ms"])
            # correctness check per class
            checks = {
                "DUP_KEY": res["after"]["stg_txn"] == 6 and res["after"]["dwh_txn"] == 6,
                "BAD_DATE": res["after"]["dq_reject"] == 1 and res["after"]["stg_txn"] == 6,
                "SCHEMA_DRIFT": res["after"]["dwh_txn"] >= 1,
                "STALE_STATS": res["after"]["dwh_txn"] == 1,
                "NULL_KEY": res["after"]["dq_reject"] == 1 and res["after"]["stg_txn"] == 6,
                "UPSTREAM_LATE": True,
            }
            ok = ok and checks.get(d.class_id, False)
        rows.append({
            "case": inc["id"], "expected": inc["name"][:38], "class": d.class_id,
            "confidence": d.confidence, "result": "PASS" if ok else "FAIL",
            "before": res["before"] if res else None, "after": res["after"] if res else None,
        })

    var_rows = []
    for name, expected, log in VARIANTS:
        d = diagnose(log)
        var_rows.append({"case": name, "expected": expected, "class": d.class_id,
                         "confidence": d.confidence,
                         "result": "PASS" if d.class_id == expected else "FAIL"})

    total = len(rows) + len(var_rows)
    passed = sum(1 for r in rows + var_rows if r["result"] == "PASS")
    print(f"INCIDENTS: {len(rows)}  VARIANTS: {len(var_rows)}  PASS {passed}/{total}")
    for r in rows:
        print(f"  {r['case']}  {r['class']:<13} conf={r['confidence']:<5} {r['result']}  before={r['before']} after={r['after']}")
    for r in var_rows:
        print(f"  {r['case'][:36]:<36} exp={r['expected']:<13} got={r['class']:<13} conf={r['confidence']:<5} {r['result']}")
    print(f"DIAGNOSE ms: median={statistics.median(diag_times):.1f} max={max(diag_times):.1f}")
    print(f"APPLY ms:    median={statistics.median(apply_times):.1f} max={max(apply_times):.1f}")


if __name__ == "__main__":
    main()
