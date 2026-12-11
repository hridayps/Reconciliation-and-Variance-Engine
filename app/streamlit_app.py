"""TRACE Interactive Risk Controller & Executive Workstation (Streamlit)."""

from __future__ import annotations

import html
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from trace_recon.config import load_config  # noqa: E402
from trace_recon.exceptions import (  # noqa: E402
    AuditTrail,
    FourEyesViolationError,
    InvalidTransitionError,
    transition_exception,
    verify_audit_chain,
)
from trace_recon.flows import run_reconciliation_pipeline  # noqa: E402
from trace_recon.models import ExceptionStatus  # noqa: E402

st.set_page_config(
    page_title="TRACE | Trade-to-Ledger Reconciliation & Exception Control Engine",
    page_icon=":shield:",
    layout="wide",
)

cfg = load_config()
outputs_dir = cfg.outputs_dir
latest_meta_path = outputs_dir / "latest_run.json"

st.title("TRACE: Trade-to-Ledger Reconciliation & Exception Control Engine")
st.caption(
    "Automated Financial Controls & Regulatory QA Framework | "
    "Disclaimer: Trade & GL data is synthetic; Module B SEC tie-out is a public-data exercise."
)

@st.cache_resource(show_spinner="Initializing 10,000-trade TRACE demonstration run...")
def _ensure_demo_run() -> str:
    if not latest_meta_path.exists():
        run_reconciliation_pipeline(
            as_of_date=date(2025, 12, 31),
            n_trades=10_000,
            seed=42,
            run_id="TRACE-DEMO-10K",
            cfg=cfg,
        )
    return str(latest_meta_path)


_ensure_demo_run()

meta = json.loads(latest_meta_path.read_text(encoding="utf-8"))
run_dir = outputs_dir / "runs" / meta["run_id"]

exc_df = pd.read_parquet(run_dir / "exceptions.parquet") if (run_dir / "exceptions.parquet").exists() else pd.DataFrame()
dq_df = pd.read_csv(run_dir / "dq_checks.csv") if (run_dir / "dq_checks.csv").exists() else pd.DataFrame()
pass_df = pd.read_csv(run_dir / "pass_stats.csv") if (run_dir / "pass_stats.csv").exists() else pd.DataFrame()
cls_df = pd.read_csv(run_dir / "classifier_metrics.csv") if (run_dir / "classifier_metrics.csv").exists() else pd.DataFrame()
cm_df = pd.read_csv(run_dir / "confusion_matrix.csv", index_col=0) if (run_dir / "confusion_matrix.csv").exists() else pd.DataFrame()
commentary = (run_dir / "variance_commentary.txt").read_text(encoding="utf-8") if (run_dir / "variance_commentary.txt").exists() else ""

def _fmt_usd(val: float) -> str:
    if val >= 1e9:
        return f"${val / 1e9:,.2f}B"
    if val >= 1e6:
        return f"${val / 1e6:,.2f}M"
    return f"${val:,.0f}"


# Top KPI Bar
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Auto-Match Rate", f"{meta['auto_match_rate_pct']:.2f}%")
k2.metric("Break Detection Recall", f"{meta['detection_recall_pct']:.2f}%")
k3.metric("Rules Accuracy", f"{meta['rules_accuracy_pct']:.2f}%")
k4.metric("Total Exceptions", f"{meta['total_exceptions']:,}")
k5.metric("Gross Variance (USD)", _fmt_usd(float(meta["total_abs_variance_usd"])))

tabs = st.tabs(
    [
        "1. Executive Overview",
        "2. Matching Cascade & DQ Gate",
        "3. Root-Cause & Validation",
        "4. Exception Workflow & Audit",
        "5. Module B: SEC EDGAR Tie-Out",
        "6. Run Lineage",
    ]
)

with tabs[0]:
    st.subheader("Auto-Drafted Stakeholder Variance Commentary")
    st.html(
        "<div style='background:rgba(148,163,184,0.12);border-left:4px solid #3b82f6;"
        "padding:12px 16px;border-radius:6px;white-space:pre-wrap;font-family:monospace;"
        f"font-size:0.88rem;line-height:1.5;'>{html.escape(commentary)}</div>"
    )

    if len(exc_df):
        c1, c2 = st.columns(2)
        with c1:
            by_tier = (
                exc_df.groupby("materiality_tier", as_index=False)
                .agg(
                    abs_variance_usd=("abs_variance_usd", "sum"),
                    exception_count=("exception_id", "count"),
                )
                .sort_values("materiality_tier")
            )
            by_tier["abs_var_plot"] = by_tier["abs_variance_usd"].clip(lower=1.0)
            fig_tier = px.bar(
                by_tier,
                x="materiality_tier",
                y="abs_var_plot",
                text="exception_count",
                log_y=True,
                title="Gross Variance (USD, Log Scale) & Count by Materiality Tier",
                color="materiality_tier",
                labels={"abs_var_plot": "Gross Variance USD (Log)", "exception_count": "Count"},
            )
            fig_tier.update_traces(texttemplate="%{text:,} breaks", textposition="outside")
            st.plotly_chart(fig_tier, use_container_width=True)
        with c2:
            by_entity = (
                exc_df.groupby(["legal_entity", "asset_class"], as_index=False)
                .agg(
                    abs_variance_usd=("abs_variance_usd", "sum"),
                    exception_count=("exception_id", "count"),
                )
            )
            fig_ent = px.bar(
                by_entity,
                x="legal_entity",
                y="exception_count",
                color="asset_class",
                hover_data={"abs_variance_usd": ":,.2f"},
                title="Exception Count by Legal Entity & Asset Class (Hover for USD)",
                labels={"exception_count": "Exception Count"},
            )
            st.plotly_chart(fig_ent, use_container_width=True)

with tabs[1]:
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Six-Pass Matching Cascade")
        st.dataframe(pass_df, use_container_width=True)
        if len(pass_df):
            fig_pass = px.funnel(pass_df, x="blotter_trades", y="match_pass", title="Match Funnel by Pass")
            st.plotly_chart(fig_pass, use_container_width=True)
    with c2:
        st.subheader(f"Data-Quality Gate ({meta['dq_passed']}/{meta['dq_total']} Passed)")
        st.dataframe(dq_df, use_container_width=True)

with tabs[2]:
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Root-Cause Classification Precision & Recall")
        st.dataframe(cls_df, use_container_width=True)
        if len(exc_df):
            by_bt = exc_df["predicted_break_type"].value_counts().reset_index()
            by_bt.columns = ["break_type", "count"]
            fig_bt = px.bar(by_bt, x="count", y="break_type", orientation="h", title="Detected Breaks by Root Cause")
            st.plotly_chart(fig_bt, use_container_width=True)
    with c2:
        st.subheader("Confusion Matrix vs. Hidden Ground Truth")
        if len(cm_df):
            fig_cm = px.imshow(cm_df, text_auto=True, aspect="auto", title="Rules Classifier Confusion Matrix")
            st.plotly_chart(fig_cm, use_container_width=True)

with tabs[3]:
    st.subheader("Exception Queue & Interactive State-Machine Governance")
    audit_path = run_dir / "audit_trail.jsonl"
    chain_res = verify_audit_chain(audit_path)
    if chain_res.valid:
        st.success(f"Audit Chain Verified: {chain_res.message}")
    else:
        st.error(f"Audit Chain Tampering Detected: {chain_res.message}")

    if len(exc_df):
        tier_filter = st.multiselect(
            "Filter by Materiality Tier",
            options=sorted(exc_df["materiality_tier"].unique().tolist()),
            default=sorted(exc_df["materiality_tier"].unique().tolist()),
        )
        filtered = exc_df[exc_df["materiality_tier"].isin(tier_filter)]
        st.dataframe(filtered.head(200), use_container_width=True)

        st.markdown("#### Interactive Exception Transition (Enforces State Machine & Four-Eyes)")
        sample_ids = filtered["exception_id"].head(50).tolist()
        if sample_ids:
            sel_id = st.selectbox("Select Exception ID", sample_ids)
            sel_row = exc_df[exc_df["exception_id"] == sel_id].iloc[0].to_dict()
            col_a, col_b, col_c = st.columns(3)
            new_status = col_a.selectbox("Target Status", [s.value for s in ExceptionStatus])
            actor = col_b.text_input("Preparer / Controller", value="analyst_jdoe")
            approver = col_c.text_input("Independent Approver (Four-Eyes)", value="")
            notes = st.text_input("Investigation / Resolution Notes", value="Reviewed FX fixing vs ECB policy.")

            if st.button("Apply Governed Transition"):
                try:
                    trail = AuditTrail(audit_path)
                    updated = transition_exception(
                        row=sel_row,
                        target_status=ExceptionStatus(new_status),
                        actor=actor,
                        sla_cfg=cfg.sla,
                        notes=notes,
                        approver=approver or None,
                        audit_trail=trail,
                    )
                    exc_df.loc[exc_df["exception_id"] == sel_id, ["status", "approver", "resolution_notes"]] = [
                        updated["status"],
                        updated.get("approver"),
                        updated.get("resolution_notes"),
                    ]
                    exc_df.to_parquet(run_dir / "exceptions.parquet", index=False)
                    st.success(f"Transitioned {sel_id} -> {new_status} and appended hash-chained audit event.")
                except (InvalidTransitionError, FourEyesViolationError) as err:
                    st.error(f"Control Blocked Transition: {err}")

with tabs[4]:
    st.subheader("Module B: SEC EDGAR XBRL External-Reporting QA & Scale Sanity Check")
    bi_dir = outputs_dir / "bi"
    sec_qa = pd.read_csv(bi_dir / "sec_qa_checks.csv") if (bi_dir / "sec_qa_checks.csv").exists() else pd.DataFrame()
    sec_recon = pd.read_csv(bi_dir / "sec_internal_vs_external.csv") if (bi_dir / "sec_internal_vs_external.csv").exists() else pd.DataFrame()
    sec_bridge = pd.read_csv(bi_dir / "sec_qoq_bridge.csv") if (bi_dir / "sec_qoq_bridge.csv").exists() else pd.DataFrame()

    st.markdown("**Automated Financial Reporting QA Checks (SEC EDGAR XBRL)**")
    st.dataframe(sec_qa, use_container_width=True)
    st.markdown("**Synthetic Book vs. Public SEC Filing Scale Sanity Check (Not an Accounting Tie-Out)**")
    st.dataframe(sec_recon, use_container_width=True)

    if len(sec_bridge):
        fig_wf = go.Figure(
            go.Waterfall(
                name="ACL QoQ Bridge",
                orientation="v",
                measure=sec_bridge["measure"].tolist(),
                x=sec_bridge["step"].tolist(),
                y=sec_bridge["amount_usd"].tolist(),
            )
        )
        fig_wf.update_layout(title="QoQ Allowance for Credit Losses Movement Bridge (USD)")
        st.plotly_chart(fig_wf, use_container_width=True)

with tabs[5]:
    st.subheader("Execution Lineage & Reproducibility Metadata")
    st.json(meta)
