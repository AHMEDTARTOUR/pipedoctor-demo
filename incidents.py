"""Synthetic incident library for the PipeDoctor demo (no real data)."""

INCIDENTS = [
    {
        "id": "INC-1041",
        "name": "Nightly transaction load failed — duplicate key",
        "job": "LOAD_TXN_V2",
        "run": "R-48213",
        "severity": "High",
        "impact": "Target table frozen since 02:10. Downstream branch dashboard has no fresh data.",
        "log": """2026-12-21 02:10:05 INFO  RUN=48213 JOB=LOAD_TXN_V2 STEP=EXTRACT source=ods.txn_extract
2026-12-21 02:10:07 INFO  RUN=48213 STEP=EXTRACT rows_read=6
2026-12-21 02:10:09 INFO  RUN=48213 STEP=STAGE target=stg.txn_stage rows_written=6
2026-12-21 02:10:11 WARN  RUN=48213 STEP=LOAD_TARGET table=dwh.txn_fact
2026-12-21 02:10:11 ERROR RUN=48213 E3803 Duplicate primary key violation on dwh.txn_fact
2026-12-21 02:10:11 ERROR RUN=48213 Detail: duplicate key txn_id=1001 (2 rows in staging)
2026-12-21 02:10:12 ERROR RUN=48213 Rows loaded=0 rows_rejected=0
2026-12-21 02:10:12 ERROR RUN=48213 Job aborted. Transaction rolled back.
2026-12-21 02:10:12 INFO  RUN=48213 Dependency: upstream resend detected batch=B-20261221-01 attempt=2""",
    },
    {
        "id": "INC-1042",
        "name": "Nightly load aborted — source date format drift",
        "job": "LOAD_TXN_V2",
        "run": "R-48213",
        "severity": "High",
        "impact": "Whole batch rejected for one malformed date. 6 rows, 1 bad.",
        "log": """2026-12-21 02:10:05 INFO  RUN=48213 JOB=LOAD_TXN_V2 STEP=EXTRACT source=ods.txn_extract
2026-12-21 02:10:07 INFO  RUN=48213 STEP=EXTRACT rows_read=6
2026-12-21 02:10:08 ERROR RUN=48213 E101 DATE_PARSE_ERROR row_id=1003 TXN_DATE=20261340 expected=YYYYMMDD
2026-12-21 02:10:09 ERROR RUN=48213 Rows loaded=0 rows_rejected=0
2026-12-21 02:10:09 ERROR RUN=48213 Transaction rolled back. No target rows committed.""",
    },
    {
        "id": "INC-1043",
        "name": "Load failed after upstream renamed a column",
        "job": "LOAD_TXN_V2",
        "run": "R-48213",
        "severity": "Medium",
        "impact": "Job fails at parse time every night until the mapping is updated.",
        "log": """2026-12-21 02:10:05 INFO  RUN=48213 JOB=LOAD_TXN_V2 STEP=EXTRACT source=ods.txn_extract
2026-12-21 02:10:06 ERROR RUN=48213 3807 Column TXN_AMT not found in source ods.txn_extract
2026-12-21 02:10:06 ERROR RUN=48213 Source columns published: TXN_ID, AMOUNT, TXN_DATE, BRANCH_CODE
2026-12-21 02:10:07 ERROR RUN=48213 Step STAGE aborted before any row was read.""",
    },
    {
        "id": "INC-1044",
        "name": "SLA breach — target load ran 4.6x baseline",
        "job": "LOAD_TXN_V2",
        "run": "R-48213",
        "severity": "Medium",
        "impact": "Data arrives after the 06:00 branch cut-off; the dashboard refreshes late.",
        "log": """2026-12-21 02:10:05 INFO  RUN=48213 JOB=LOAD_TXN_V2 STEP=EXTRACT source=ods.txn_extract
2026-12-21 02:10:40 INFO  RUN=48213 STEP=LOAD_TARGET table=dwh.txn_fact rows_read=1204553
2026-12-21 05:22:49 WARN  RUN=48213 SLA_BREACH elapsed=03:12:44 baseline=00:42:10
2026-12-21 05:22:49 WARN  RUN=48213 STATS_STALE table=dwh.txn_fact last_collect=2026-09-02
2026-12-21 05:22:50 INFO  RUN=48213 Plan: full table scan chosen instead of partition access path.""",
    },
    {
        "id": "INC-1045",
        "name": "Load rejected — missing branch code in source",
        "job": "LOAD_TXN_V2",
        "run": "R-48213",
        "severity": "High",
        "impact": "Batch rejected; branch totals missing one governorate until rerun.",
        "log": """2026-12-21 02:10:05 INFO  RUN=48213 JOB=LOAD_TXN_V2 STEP=EXTRACT source=ods.txn_extract
2026-12-21 02:10:07 INFO  RUN=48213 STEP=EXTRACT rows_read=6
2026-12-21 02:10:08 ERROR RUN=48213 3806 NOT NULL constraint violated column=branch_code rows=1
2026-12-21 02:10:08 ERROR RUN=48213 Rows loaded=0 rows_rejected=0""",
    },
    {
        "id": "INC-1046",
        "name": "Job started against an empty extract",
        "job": "LOAD_TXN_V2",
        "run": "R-48213",
        "severity": "Low",
        "impact": "No data defect; the upstream file arrived 2h11m after the cut-off.",
        "log": """2026-12-21 01:29:58 INFO  RUN=48213 JOB=LOAD_TXN_V2 WAIT dependency=ods.txn_extract expected=01:30
2026-12-21 03:41:12 ERROR RUN=48213 9001 Upstream file not found at cut-off arrived=03:41
2026-12-21 03:41:12 ERROR RUN=48213 Dependency unsatisfied. Job started with an empty extract.""",
    },
]

INCIDENT_BY_ID = {i["id"]: i for i in INCIDENTS}
