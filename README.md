# PipeDoctor — pipeline diagnosis agent

Public demo built for the Create AI Agents Championship (Dubai Chamber of Digital Economy).

PipeDoctor watches ELT / data-warehouse runs, diagnoses the root cause of a failed or
degraded run, writes the remediation, and applies it only after a named engineer
approves it.

**Demo access:** username `judge`, password `PipeDoctor2027`

Everything runs on synthetic data in an in-memory sandbox. No real warehouse, customer
or bank system is connected.

## Files

- `app.py` — Streamlit interface.
- `engine.py` — deterministic reasoning core: log parsing, failure-family scoring,
  remediation planning, sandboxed execution and validation.
- `incidents.py` — six synthetic incident logs.
- `tests.py` — 18-case test harness (6 incidents + 12 unseen variants).
- `make_evidence.py` — regenerates `evidence.json`, shown in the Evidence tab.

## Run locally

```
pip install -r requirements.txt
streamlit run app.py
```
