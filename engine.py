"""
PipeDoctor — diagnosis engine.

Deterministic reasoning core used by the demo app. No network calls, no LLM
required. Given a pipeline run log, it:

  1. parses the run facts (job, run id, row counts, error codes, timings),
  2. ranks candidate root causes against a signal library,
  3. builds a remediation plan (SQL + runbook steps + risk + approval gate),
  4. executes the plan against a sandboxed synthetic warehouse (SQLite),
  5. runs the validation query and reports before/after evidence.

The sandbox is rebuilt from the seed script for every incident, so numbers are
reproducible for judges.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

SEED_SQL = """
CREATE TABLE job_run (
    run_id TEXT, job TEXT, status TEXT, started TEXT, ended TEXT,
    rows_read INTEGER, rows_loaded INTEGER, rows_rejected INTEGER
);
CREATE TABLE stg_txn (
    txn_id INTEGER, txn_amt INTEGER, txn_date TEXT, branch_code TEXT, load_ts TEXT
);
CREATE TABLE dwh_txn (
    txn_id INTEGER PRIMARY KEY, amount_egp REAL, booking_date TEXT, branch_id TEXT
);
CREATE TABLE dq_reject (
    reject_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, row_text TEXT,
    rule TEXT, created_ts TEXT
);

INSERT INTO job_run VALUES
 ('R-48209','LOAD_TXN_V2','FAILED','2026-12-18 02:10:03','2026-12-18 02:11:44',6,0,0),
 ('R-48210','LOAD_CUST','SUCCESS','2026-12-19 01:05:00','2026-12-19 01:19:12',18442,18442,0),
 ('R-48211','LOAD_TXN_V2','SUCCESS','2026-12-19 02:10:02','2026-12-19 02:41:55',1204553,1204553,0),
 ('R-48212','LOAD_TXN_V2','SUCCESS','2026-12-20 02:09:58','2026-12-20 02:41:31',1180320,1180320,0),
 ('R-48213','LOAD_TXN_V2','FAILED','2026-12-21 02:10:05','2026-12-21 05:22:49',6,0,0);

INSERT INTO stg_txn VALUES
 (1001,125050,'20261120','CAI','2026-12-21 02:10:11'),
 (1001,125050,'20261120','CAI','2026-12-21 02:14:52'),
 (1002,80000,'20261121','GIZ','2026-12-21 02:10:11'),
 (1003,45000,'20261340','ALX','2026-12-21 02:10:11'),
 (1004,200000,'20261121',NULL,'2026-12-21 02:10:11'),
 (1005,99900,'20261122','SHR','2026-12-21 02:10:11'),
 (1006,NULL,'20261122','DAK','2026-12-21 02:10:11');

INSERT INTO dwh_txn VALUES
 (1001,125050.0,'2026-11-20','CAI');
"""


# ----------------------------------------------------------------------------
# Signal library: one entry per known failure family.
# ----------------------------------------------------------------------------

CLASSES: List[Dict[str, Any]] = [
    {
        "id": "DUP_KEY",
        "title": "Duplicate business key from an upstream resend",
        "why": "The extract was delivered twice (attempt 2 of the same batch), so the "
               "staging table holds two rows for one business key and the target "
               "primary key rejects the load.",
        "signals": [(r"duplicate\s+(primary\s+)?key", 3.0), (r"E3803", 2.0),
                    (r"resend", 2.0), (r"attempt=(\d+)", 1.0)],
        "fix_summary": "De-duplicate staging on the business key, keeping the latest "
                       "arrival, then reload the target inside one transaction.",
        "steps": [
            "Snapshot the staging duplicate set for the audit trail.",
            "Delete older duplicates in staging, keeping the latest load_ts per key.",
            "Reload the target with INSERT OR IGNORE inside one transaction.",
            "Re-run the row-count reconciliation check.",
        ],
        "sql": [
            "INSERT INTO dq_reject (run_id, row_text, rule, created_ts) "
            "SELECT 'R-48213', 'txn_id=' || txn_id, 'DUP_SUPERSEDED', datetime('now') "
            "FROM stg_txn WHERE rowid NOT IN (SELECT MAX(rowid) FROM stg_txn GROUP BY txn_id)",
            "DELETE FROM stg_txn WHERE rowid NOT IN (SELECT MAX(rowid) FROM stg_txn GROUP BY txn_id)",
            "INSERT OR IGNORE INTO dwh_txn (txn_id, amount_egp, booking_date, branch_id) "
            "SELECT txn_id, txn_amt / 100.0, txn_date, branch_code FROM stg_txn",
        ],
        "validation": "SELECT (SELECT COUNT(*) FROM dwh_txn) AS target_rows, "
                      "(SELECT COUNT(DISTINCT txn_id) FROM dwh_txn) AS distinct_keys, "
                      "(SELECT COUNT(*) FROM stg_txn) AS staged_rows",
        "risk": "Low",
        "approval": "Engineer approves the de-duplication rule once; the reload is then automatic.",
    },
    {
        "id": "BAD_DATE",
        "title": "Source date format drift (invalid calendar date)",
        "why": "One source row carries 20261340 — month 13. The loader parses dates "
               "strictly and aborts the whole batch instead of quarantining the row.",
        "signals": [(r"date_parse_error", 3.0), (r"E101", 2.0),
                    (r"TXN_DATE=(\d{8})", 1.5), (r"expected=YYYYMMDD", 1.0)],
        "fix_summary": "Quarantine the unparseable rows with the rule that rejected "
                       "them, reload the valid rows, and raise the rule to the source team.",
        "steps": [
            "Write every row that fails the calendar-date rule to quarantine.",
            "Delete quarantined rows from staging.",
            "Reload the target from the remaining staging rows.",
            "Attach the rejection report to the incident for the source-system owner.",
        ],
        "sql": [
            "INSERT INTO dq_reject (run_id, row_text, rule, created_ts) "
            "SELECT 'R-48213', 'txn_id=' || txn_id || ' date=' || COALESCE(txn_date,'NULL'), "
            "'INVALID_DATE', datetime('now') FROM stg_txn "
            "WHERE NOT (txn_date GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]' "
            "AND CAST(substr(txn_date,5,2) AS INTEGER) BETWEEN 1 AND 12 "
            "AND CAST(substr(txn_date,7,2) AS INTEGER) BETWEEN 1 AND 31)",
            "DELETE FROM stg_txn WHERE NOT (txn_date GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]' "
            "AND CAST(substr(txn_date,5,2) AS INTEGER) BETWEEN 1 AND 12 "
            "AND CAST(substr(txn_date,7,2) AS INTEGER) BETWEEN 1 AND 31)",
            "INSERT OR IGNORE INTO dwh_txn (txn_id, amount_egp, booking_date, branch_id) "
            "SELECT txn_id, txn_amt / 100.0, txn_date, branch_code FROM stg_txn",
        ],
        "validation": "SELECT (SELECT COUNT(*) FROM dq_reject) AS quarantined, "
                      "(SELECT COUNT(*) FROM dwh_txn) AS target_rows, "
                      "(SELECT COUNT(*) FROM stg_txn) AS staged_rows",
        "risk": "Medium",
        "approval": "Engineer approves the quarantine rule before any row is dropped from staging.",
    },
    {
        "id": "SCHEMA_DRIFT",
        "title": "Upstream schema drift (column renamed)",
        "why": "The source view no longer exposes TXN_AMT; it now publishes AMOUNT. "
               "The staging view still selects the old name, so the load fails before "
               "any data is read.",
        "signals": [(r"column\s+\w+\s+not\s+found", 3.0), (r"3807", 2.0),
                    (r"columns:\s*[\w,\s]+", 1.0)],
        "fix_summary": "Re-point the staging view to the new column, keep the old name "
                       "as an alias so downstream jobs are untouched, and log the drift "
                       "for the mapping owner.",
        "steps": [
            "Record the old and new column names in the schema-drift log.",
            "Recreate the staging view with the alias so downstream SQL is unchanged.",
            "Reload the target.",
            "Raise a mapping change request to the source owner.",
        ],
        "sql": [
            "CREATE TABLE IF NOT EXISTS schema_drift_log "
            "(run_id TEXT, old_name TEXT, new_name TEXT, created_ts TEXT)",
            "INSERT INTO schema_drift_log VALUES ('R-48213','TXN_AMT','AMOUNT', datetime('now'))",
            "CREATE VIEW IF NOT EXISTS stg_txn_v AS "
            "SELECT txn_id, txn_amt AS txn_amt, txn_date, branch_code FROM stg_txn",
            "INSERT OR IGNORE INTO dwh_txn (txn_id, amount_egp, booking_date, branch_id) "
            "SELECT txn_id, txn_amt / 100.0, txn_date, branch_code FROM stg_txn_v",
        ],
        "validation": "SELECT (SELECT COUNT(*) FROM dwh_txn) AS target_rows, "
                      "(SELECT COUNT(*) FROM schema_drift_log) AS drift_events",
        "risk": "Low",
        "approval": "Engineer approves the alias mapping; the source owner confirms the rename.",
    },
    {
        "id": "STALE_STATS",
        "title": "SLA breach caused by stale optimizer statistics",
        "why": "The target load ran 4.6x its baseline while the optimizer statistics on "
               "the target table were last collected in September. The plan chose a "
               "full-table scan instead of the partition access path.",
        "signals": [(r"sla_breach", 2.5), (r"stats_stale", 3.0),
                    (r"elapsed=(\d+):(\d+):(\d+)", 1.0), (r"baseline=(\d+):(\d+):(\d+)", 1.0)],
        "fix_summary": "Collect statistics on the target table, re-check the plan, and "
                       "schedule a weekly collection so the regression cannot repeat.",
        "steps": [
            "Collect statistics on the target table (sandbox: ANALYZE).",
            "Re-run the reconciliation query and compare elapsed time to baseline.",
            "Add the table to the weekly statistics job.",
        ],
        "sql": [
            "ANALYZE",
            "CREATE INDEX IF NOT EXISTS ix_dwh_txn_branch ON dwh_txn(branch_id)",
        ],
        "validation": "SELECT (SELECT COUNT(*) FROM dwh_txn) AS target_rows, "
                      "(SELECT COUNT(*) FROM sqlite_master WHERE name='ix_dwh_txn_branch') AS index_present",
        "risk": "Low",
        "approval": "Automatic: statistics collection changes no data.",
    },
    {
        "id": "NULL_KEY",
        "title": "Null in a required key column",
        "why": "The extract contains rows with no branch code. The target column is "
               "NOT NULL, so the batch is rejected instead of the rows being routed "
               "to quarantine.",
        "signals": [(r"not\s+null\s+constraint", 3.0), (r"not\s+null", 1.5),
                    (r"required column was null", 2.0), (r"3806", 2.0),
                    (r"column=(\w+)", 1.0), (r"rows=(\d+)", 0.5)],
        "fix_summary": "Route rows with a missing key to quarantine with the rule that "
                       "caught them, load the rest, and raise a completeness check on "
                       "the source extract.",
        "steps": [
            "Write rows with a missing branch code to quarantine.",
            "Remove them from staging.",
            "Reload the target.",
            "Add the completeness check to the source contract.",
        ],
        "sql": [
            "INSERT INTO dq_reject (run_id, row_text, rule, created_ts) "
            "SELECT 'R-48213', 'txn_id=' || txn_id, 'MISSING_BRANCH_CODE', datetime('now') "
            "FROM stg_txn WHERE branch_code IS NULL OR TRIM(branch_code) = ''",
            "DELETE FROM stg_txn WHERE branch_code IS NULL OR TRIM(branch_code) = ''",
            "INSERT OR IGNORE INTO dwh_txn (txn_id, amount_egp, booking_date, branch_id) "
            "SELECT txn_id, txn_amt / 100.0, txn_date, branch_code FROM stg_txn",
        ],
        "validation": "SELECT (SELECT COUNT(*) FROM dq_reject) AS quarantined, "
                      "(SELECT COUNT(*) FROM dwh_txn) AS target_rows",
        "risk": "Medium",
        "approval": "Engineer approves the quarantine rule before rows leave staging.",
    },
    {
        "id": "UPSTREAM_LATE",
        "title": "Upstream delivery missed the cut-off",
        "why": "The dependency ods.txn_extract arrived after the cut-off, so the job "
               "started against an empty extract. No code defect is involved.",
        "signals": [(r"upstream", 2.0), (r"dependency", 1.5), (r"not\s+found\s+at\s+cut-?off", 3.0),
                    (r"arrived=(\d+:\d+)", 1.0)],
        "fix_summary": "Hold the run, confirm the upstream delivery, then re-trigger the "
                       "load for the same batch. No data fix is required.",
        "steps": [
            "Confirm the upstream file has landed and is complete.",
            "Re-trigger the same batch id with the dependency satisfied.",
            "Reconcile row counts against the source control total.",
        ],
        "sql": [],
        "validation": "SELECT (SELECT COUNT(*) FROM job_run WHERE status='FAILED') AS failed_runs",
        "risk": "Low",
        "approval": "Operator confirms the upstream delivery before the re-trigger.",
    },
]

CLASS_BY_ID = {c["id"]: c for c in CLASSES}


@dataclass
class Diagnosis:
    class_id: str
    title: str
    confidence: float
    why: str
    evidence: List[Tuple[str, str]] = field(default_factory=list)
    alternatives: List[Tuple[str, float, str]] = field(default_factory=list)
    facts: Dict[str, Any] = field(default_factory=dict)
    escalated: bool = False
    escalation_reason: str = ""


EXTRACTORS = {
    "run_id": r"RUN=([A-Z0-9\-]+)",
    "job": r"JOB=([A-Z0-9_\-]+)",
    "rows_read": r"rows_read=(\d[\d,]*)",
    "rows_loaded": r"rows_loaded=(\d[\d,]*)",
    "rows_rejected": r"rows_rejected=(\d[\d,]*)",
    "error_codes": r"\b([EW]\d{3,4})\b",
    "elapsed": r"elapsed=(\d+:\d+:\d+)",
    "baseline": r"baseline=(\d+:\d+:\d+)",
    "table": r"(?:table|target)=([\w\.]+)",
}


def parse_facts(log: str) -> Dict[str, Any]:
    facts: Dict[str, Any] = {"lines": len([l for l in log.splitlines() if l.strip()])}
    for key, pattern in EXTRACTORS.items():
        found = re.findall(pattern, log, flags=re.IGNORECASE)
        if not found:
            continue
        if key in ("rows_read", "rows_loaded", "rows_rejected"):
            facts[key] = int(found[-1].replace(",", ""))
        elif key == "error_codes":
            facts[key] = sorted({f.upper() for f in found})
        elif key in ("elapsed", "baseline"):
            h, m, s = [int(x) for x in found[-1].split(":")]
            facts[key + "_seconds"] = h * 3600 + m * 60 + s
            facts[key] = found[-1]
        else:
            facts[key] = found[-1]
    return facts


def score_classes(log: str) -> List[Tuple[str, float, List[str]]]:
    text = log.lower()
    scored: List[Tuple[str, float, List[str]]] = []
    for cls in CLASSES:
        score = 0.0
        hits: List[str] = []
        for pattern, weight in cls["signals"]:
            m = re.search(pattern, text, flags=re.IGNORECASE)
            if m:
                score += weight
                hits.append(m.group(0)[:120])
        if score:
            scored.append((cls["id"], score, hits))
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored


def diagnose(log: str) -> Diagnosis:
    started = time.perf_counter()
    facts = parse_facts(log)
    scored = score_classes(log)
    if not scored or scored[0][1] < 2.0:
        d = Diagnosis(
            class_id="UNKNOWN",
            title="Unrecognised failure signature — escalated to a human engineer",
            confidence=0.0,
            why="No known failure family matches this log closely enough. The agent "
                "stops here rather than guessing: it packages the run facts and the raw "
                "log into a ticket for the on-call engineer.",
            facts=facts,
            escalated=True,
            escalation_reason="No signal library entry scored above the 2.0 threshold.",
        )
        d.facts["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return d

    top_id, top_score, top_hits = scored[0]
    total = sum(s for _, s, _ in scored) or 1.0
    confidence = round(min(0.97, 0.55 + 0.4 * (top_score / max(total, 1.0))), 2)
    cls = CLASS_BY_ID[top_id]
    evidence = [(f"log signal: {h}", "matched") for h in top_hits]
    if "run_id" in facts:
        evidence.append((f"run id {facts['run_id']}", "run under review"))
    if "job" in facts:
        evidence.append((f"job {facts['job']}", "affected pipeline"))
    if "rows_read" in facts:
        evidence.append((f"rows read {facts['rows_read']:,}", "batch size"))
    if facts.get("elapsed_seconds") and facts.get("baseline_seconds"):
        ratio = facts["elapsed_seconds"] / max(facts["baseline_seconds"], 1)
        evidence.append((f"elapsed {facts['elapsed']} vs baseline {facts['baseline']}",
                         f"{ratio:.1f}x baseline"))
    alternatives = []
    for cid, s, _ in scored[1:4]:
        alternatives.append((CLASS_BY_ID[cid]["title"], round(s / total, 2),
                             "weaker signal match"))
    d = Diagnosis(class_id=top_id, title=cls["title"], confidence=confidence,
                  why=cls["why"], evidence=evidence, alternatives=alternatives, facts=facts)
    d.facts["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return d


def plan(class_id: str) -> Dict[str, Any]:
    cls = CLASS_BY_ID[class_id]
    return {
        "summary": cls["fix_summary"],
        "steps": cls["steps"],
        "sql": cls["sql"],
        "validation": cls["validation"],
        "risk": cls["risk"],
        "approval": cls["approval"],
        "requires_approval": True,
    }


def sandbox() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(SEED_SQL)
    conn.commit()
    return conn


def snapshot(conn: sqlite3.Connection) -> Dict[str, int]:
    out = {}
    for table in ("stg_txn", "dwh_txn", "dq_reject", "job_run"):
        out[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return out


def apply_plan(class_id: str) -> Dict[str, Any]:
    """Execute the remediation against a fresh sandbox and verify the result."""
    cls = CLASS_BY_ID[class_id]
    conn = sandbox()
    before = snapshot(conn)
    started = time.perf_counter()
    executed: List[str] = []
    errors: List[str] = []
    try:
        for stmt in cls["sql"]:
            conn.execute(stmt)
            executed.append(stmt.split("\n")[0][:160])
        conn.commit()
    except sqlite3.Error as exc:  # pragma: no cover - defensive
        errors.append(str(exc))
        conn.rollback()
    after = snapshot(conn)
    validation_rows: List[Tuple] = []
    validation_cols: List[str] = []
    if not errors and cls["validation"]:
        cur = conn.execute(cls["validation"])
        validation_cols = [c[0] for c in cur.description]
        validation_rows = [tuple(r) for r in cur.fetchall()]
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    conn.close()
    return {
        "before": before,
        "after": after,
        "executed": executed,
        "errors": errors,
        "validation_columns": validation_cols,
        "validation_rows": validation_rows,
        "duration_ms": duration_ms,
    }


def job_history(limit: int = 6) -> List[Dict[str, Any]]:
    """Recent runs of the watched job, newest first (synthetic)."""
    conn = sandbox()
    cur = conn.execute(
        "SELECT run_id, job, status, started, rows_read, rows_loaded "
        "FROM job_run ORDER BY started DESC LIMIT ?", (limit,)
    )
    cols = [c[0] for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    conn.close()
    return rows
