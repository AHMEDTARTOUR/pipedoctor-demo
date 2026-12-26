"""
PipeDoctor — interactive demo (Streamlit).

Public demo for the Create AI Agents Championship submission.
Synthetic data only. No connection to any real warehouse.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

from engine import CLASS_BY_ID, CLASSES, apply_plan, diagnose, job_history, plan
from incidents import INCIDENTS, INCIDENT_BY_ID

APP_DIR = Path(__file__).parent
DEMO_USER = "judge"
DEMO_PASS = "PipeDoctor2027"

st.set_page_config(page_title="PipeDoctor — pipeline diagnosis agent", page_icon="🩺", layout="wide")

CSS = """
<style>
  .block-container {padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1180px;}
  h1, h2, h3 {letter-spacing: -0.01em;}
  .pd-hero {background: linear-gradient(135deg,#0f2f3d 0%,#12556b 100%);
            color:#fff;padding:22px 26px;border-radius:14px;margin-bottom:18px}
  .pd-hero h1 {color:#fff;margin:0;font-size:1.85rem}
  .pd-hero p {color:#cfe6ee;margin:.35rem 0 0 0;font-size:1rem}
  .pd-card {border:1px solid #e2e8ee;border-radius:12px;padding:16px 18px;background:#fff;
            box-shadow:0 1px 2px rgba(16,40,60,.05);margin-bottom:12px}
  .pd-badge {display:inline-block;padding:2px 10px;border-radius:999px;font-size:.78rem;
             font-weight:600;margin-right:6px}
  .pd-hi {background:#fdecec;color:#a12020}
  .pd-med {background:#fff4e0;color:#8a5300}
  .pd-low {background:#e9f6ee;color:#1c6b3c}
  .pd-sim {background:#eef3f8;color:#33556e}
  .pd-muted {color:#5b6b7a;font-size:.86rem}
  .pd-step {border-left:3px solid #12556b;padding-left:12px;margin:6px 0}
  code {font-size: .84rem !important;}
  #MainMenu, [data-testid="stToolbar"], [data-testid="stDecoration"],
  [data-testid="stStatusWidget"], footer, [data-testid="stAppDeployButton"] {display:none !important;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def badge(text: str, kind: str = "sim") -> str:
    cls = {"high": "pd-hi", "medium": "pd-med", "low": "pd-low"}.get(kind, "pd-sim")
    return f'<span class="pd-badge {cls}">{text}</span>'


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def load_evidence():
    path = APP_DIR / "evidence.json"
    if path.exists():
        return json.loads(path.read_text())
    return None


def model_narration(d: "diagnose.__annotations__", log: str) -> str | None:
    """Optional model layer. Rewrites the decision in plain English; never changes it."""
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACEHUB_API_TOKEN")
    if not token:
        return None
    payload = {
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "messages": [
            {"role": "system", "content": "You explain data-pipeline incidents to engineers in 3 short sentences. Use only the facts given."},
            {"role": "user", "content": f"Diagnosis: {d.title}\nCause: {d.why}\nEvidence: {d.evidence}\nLog:\n{log[:1500]}"},
        ],
        "max_tokens": 160,
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        "https://router.huggingface.co/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.loads(r.read())
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


# ---------------------------------------------------------------- login gate
if "authed" not in st.session_state:
    st.session_state.authed = False
if "audit" not in st.session_state:
    st.session_state.audit = []

if not st.session_state.authed:
    st.markdown(
        '<div class="pd-hero"><h1>🩺 PipeDoctor</h1>'
        '<p>An agent that diagnoses failed data-pipeline runs, proposes the fix, and waits for a human to approve it.</p></div>',
        unsafe_allow_html=True,
    )
    left, right = st.columns([1.1, 1])
    with left:
        st.markdown("#### Judge access")
        with st.form("login"):
            user = st.text_input("Username", value="", placeholder="judge")
            pwd = st.text_input("Password", value="", type="password", placeholder="••••••••")
            ok = st.form_submit_button("Sign in", type="primary")
        if ok:
            if user.strip().lower() == DEMO_USER and pwd == DEMO_PASS:
                st.session_state.authed = True
                st.session_state.audit.append(f"{now_iso()}  sign-in  user=judge")
                st.rerun()
            else:
                st.error("Those credentials did not match.")
        st.markdown(
            '<p class="pd-muted">Demo credentials: <b>judge</b> / <b>PipeDoctor2027</b></p>',
            unsafe_allow_html=True,
        )
    with right:
        st.markdown(
            '<div class="pd-card"><b>What you can test</b>'
            "<ul>"
            "<li>Six synthetic production incidents, each with the real run log.</li>"
            "<li>The agent ranks the root cause, shows its evidence, and writes the fix.</li>"
            "<li>Nothing runs until you approve it; the fix then executes in a sandbox copy and is verified.</li>"
            "<li>Paste any other log to see how the agent handles a case it has not seen.</li>"
            "</ul>"
            '<span class="pd-muted">Synthetic data only. No real bank, customer or production system is connected.</span></div>',
            unsafe_allow_html=True,
        )
    st.stop()


# ---------------------------------------------------------------- app shell
st.markdown(
    '<div class="pd-hero"><h1>🩺 PipeDoctor</h1>'
    '<p>Diagnose a failed pipeline run, propose the fix, apply it only with human approval.</p></div>',
    unsafe_allow_html=True,
)
top = st.columns([3, 1, 1])
with top[0]:
    st.markdown(
        badge("SIMULATED WAREHOUSE · SYNTHETIC DATA", "sim")
        + badge("DETERMINISTIC REASONING CORE", "low"),
        unsafe_allow_html=True,
    )
with top[1]:
    st.caption(f"Session {now_iso()}")
with top[2]:
    if st.button("Sign out"):
        st.session_state.authed = False
        st.rerun()

tab_queue, tab_paste, tab_evidence, tab_how = st.tabs(
    ["Incident queue", "Paste a log", "Evidence", "How it works"]
)


def render_diagnosis(d, log: str, key_prefix: str):
    conf_pct = int(round(d.confidence * 100))
    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        st.markdown(f"### {d.title}")
        st.markdown(f'<p class="pd-muted">{d.why}</p>', unsafe_allow_html=True)
    with c2:
        st.metric("Confidence", f"{conf_pct}%")
    with c3:
        st.metric("Decision time", f"{d.facts.get('elapsed_ms', 0)} ms")

    if d.escalated:
        st.warning(
            "No known failure family matched this log. PipeDoctor does not guess: it packages the "
            "run facts into a ticket and escalates to the on-call engineer."
        )
        st.json(d.facts)
        return

    left, right = st.columns([1, 1])
    with left:
        st.markdown("#### Evidence it used")
        for text, note in d.evidence:
            st.markdown(f"- **{text}** — {note}")
        if d.alternatives:
            st.markdown("#### Causes it considered and rejected")
            alt = pd.DataFrame(
                [{"candidate cause": a[0], "relative score": a[1], "why rejected": a[2]} for a in d.alternatives]
            )
            st.dataframe(alt, hide_index=True, width="stretch")
    with right:
        st.markdown("#### Run facts extracted")
        facts = {k: v for k, v in d.facts.items() if k not in ("elapsed_ms",)}
        st.dataframe(
            pd.DataFrame([{"field": k, "value": str(v)} for k, v in facts.items()]),
            hide_index=True,
            width="stretch",
        )

    p = plan(d.class_id)
    st.markdown("#### Proposed remediation")
    st.markdown(f'<div class="pd-card"><b>{p["summary"]}</b><br>'
                f'<span class="pd-muted">Risk: {p["risk"]} · Human approval: {p["approval"]}</span></div>',
                unsafe_allow_html=True)
    for i, s in enumerate(p["steps"], 1):
        st.markdown(f'<div class="pd-step"><b>Step {i}.</b> {s}</div>', unsafe_allow_html=True)
    if p["sql"]:
        st.code("\n\n".join(p["sql"]), language="sql")

    approved = st.checkbox(
        "I am the engineer on call and I approve this remediation.",
        key=f"{key_prefix}_approve",
    )
    if st.button("Apply approved fix in the sandbox", type="primary", key=f"{key_prefix}_apply",
                 disabled=not approved):
        res = apply_plan(d.class_id)
        st.session_state.audit.append(
            f"{now_iso()}  approved+applied  {d.class_id}  by=judge  statements={len(res['executed'])}"
        )
        st.markdown("#### Execution result")
        before, after = res["before"], res["after"]
        rows = []
        for t in before:
            delta = after[t] - before[t]
            rows.append({"table": t, "before": before[t], "after": after[t],
                         "change": f"{delta:+d}" if delta else "no change"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        if res["errors"]:
            st.error("Execution error: " + "; ".join(res["errors"]))
        else:
            st.success(
                f"Remediation executed in {res['duration_ms']} ms and verified by the validation query below."
            )
        if res["validation_columns"]:
            st.markdown("**Validation query**")
            st.code(p["validation"], language="sql")
            st.dataframe(pd.DataFrame(res["validation_rows"], columns=res["validation_columns"]),
                         hide_index=True, width="stretch")
        st.markdown("**Audit trail**")
        st.code("\n".join(st.session_state.audit[-4:]), language="text")
        st.caption(
            "The fix ran against an isolated sandbox copy of the synthetic warehouse. "
            "In production the same plan is applied through the change process of the customer's platform."
        )


with tab_queue:
    st.markdown("#### Open incidents")
    st.caption("Synthetic incidents modelled on Teradata ELT runs: extract → staging → target load.")
    pick = st.selectbox(
        "Select an incident",
        [i["id"] for i in INCIDENTS],
        format_func=lambda x: f"{x} · {INCIDENT_BY_ID[x]['name']}",
    )
    inc = INCIDENT_BY_ID[pick]
    sev = inc["severity"].lower()
    st.markdown(
        badge(inc["severity"], sev) + badge(inc["job"], "sim") + badge(inc["run"], "sim"),
        unsafe_allow_html=True,
    )
    st.markdown(f'<p class="pd-muted">{inc["impact"]}</p>', unsafe_allow_html=True)
    st.code(inc["log"], language="text")
    with st.expander("Recent runs of this job", expanded=False):
        st.dataframe(pd.DataFrame(job_history()), hide_index=True, width="stretch")

    if st.button("Diagnose this run", type="primary", key="diag_inc"):
        with st.status("Agent working", expanded=True) as status:
            st.write("Parsing the run log and extracting run facts…")
            d = diagnose(inc["log"])
            time.sleep(0.25)
            st.write(f"Matching against the failure library — {len(d.evidence)} signals found…")
            time.sleep(0.25)
            if not d.escalated:
                p_ = plan(d.class_id)
                st.write(f"Ranking causes and drafting the remediation ({len(p_['sql'])} statements)…")
                time.sleep(0.25)
                status.update(label="Diagnosis complete", state="complete")
            else:
                status.update(label="No confident match — escalated", state="error")
        st.session_state.current_diag = d
        st.session_state.current_key = pick
        st.session_state.audit.append(f"{now_iso()}  diagnosed  {pick}  class={d.class_id}  conf={d.confidence}")

    if st.session_state.get("current_key") == pick and st.session_state.get("current_diag"):
        render_diagnosis(st.session_state.current_diag, inc["log"], key_prefix="inc")

with tab_paste:
    st.markdown("#### Bring your own log")
    st.caption(
        "Paste any pipeline run log. The agent matches it against its failure library. "
        "If nothing matches closely it escalates instead of guessing."
    )
    text = st.text_area("Run log", height=220,
                        placeholder="2026-12-21 02:10:11 ERROR RUN=48213 E3803 Duplicate primary key violation ...")
    if st.button("Diagnose pasted log", type="primary", key="diag_paste"):
        if not text.strip():
            st.warning("Paste a log first.")
        else:
            d = diagnose(text)
            st.session_state.current_diag = d
            st.session_state.current_key = "PASTED"
            st.session_state.audit.append(f"{now_iso()}  diagnosed  PASTED  class={d.class_id}")
    if st.session_state.get("current_key") == "PASTED" and st.session_state.get("current_diag"):
        d = st.session_state.current_diag
        narration = model_narration(d, text) if not d.escalated else None
        if narration:
            st.info("Model narration (optional layer): " + narration)
        render_diagnosis(d, text, key_prefix="paste")

with tab_evidence:
    st.markdown("#### Test evidence")
    ev = load_evidence()
    if not ev:
        st.warning("Evidence file missing.")
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Test cases passed", f"{ev['passed']}/{ev['total']}")
        m2.metric("Median diagnosis", f"{ev['diag_ms']} ms")
        m3.metric("Median apply+verify", f"{ev['apply_ms']} ms")
        m4.metric("Human approvals required", "1 per fix")
        st.markdown("##### Incidents")
        st.dataframe(pd.DataFrame(ev["incidents"]), hide_index=True, width="stretch")
        st.markdown("##### Unseen variants (different wording, ids and tables)")
        st.dataframe(pd.DataFrame(ev["variants"]), hide_index=True, width="stretch")
        st.markdown("##### Known limitations")
        for lim in ev["limitations"]:
            st.markdown(f"- {lim}")

with tab_how:
    st.markdown("#### What the agent does")
    st.markdown(
        "1. **Trigger** — a failed run, or an engineer pasting a log.\n"
        "2. **Parse** — extracts job, run id, row counts, error codes, timings and tables from the log.\n"
        "3. **Decide** — scores the log against a library of failure families, ranks the causes, and reports confidence.\n"
        "4. **Plan** — writes the remediation: SQL statements, runbook steps, risk level and the approval it needs.\n"
        "5. **Act, with a gate** — nothing executes until a named engineer approves it.\n"
        "6. **Verify** — runs the validation query and shows before/after row counts.\n"
        "7. **Record** — writes an audit entry for the decision and the execution."
    )
    st.markdown("#### Human oversight")
    st.markdown(
        "- Every remediation is gated on an explicit engineer approval.\n"
        "- Low-confidence or unrecognised logs are escalated, never guessed.\n"
        "- The audit trail records who approved what, when, and which statements ran."
    )
    st.markdown("#### Data handling in this demo")
    st.markdown(
        "- Synthetic data only: 6 transactions, 5 job runs, no real account or customer data.\n"
        "- Each session gets its own in-memory sandbox, destroyed when the session ends.\n"
        "- No external warehouse, no credentials, no outbound data."
    )
    st.markdown("#### Where the model is")
    st.markdown(
        "The diagnosis and the fix come from the deterministic reasoning core, so every decision is "
        "reproducible and auditable. An optional model layer can rewrite the explanation in plain "
        "English; it cannot change the diagnosis, the SQL or the approval gate."
    )
    st.markdown("#### Production shape (roadmap, not in this demo)")
    st.markdown(
        "- Read-only connection to the warehouse's job log and data-quality tables.\n"
        "- Rules and remediation plans live in the customer's own repository, versioned and reviewed.\n"
        "- In-bank deployment on an on-premise server with the model running locally (Ollama), no data leaving the bank."
    )
    st.caption("PipeDoctor · synthetic demo for the Create AI Agents Championship · built by Ahmed Tartour")
