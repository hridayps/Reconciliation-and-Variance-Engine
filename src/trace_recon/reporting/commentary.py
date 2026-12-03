"""Deterministic template-driven variance commentary engine (Stage 8)."""

from __future__ import annotations

from typing import Any

import pandas as pd


def draft_variance_commentary(
    exceptions_df: pd.DataFrame,
    run_metadata: dict[str, Any],
    match_rate_pct: float,
) -> str:
    """Draft structured stakeholder variance commentary using deterministic templates.

    Note: In production Risk Reporting, any generative LLM drafting must use an approved
    internal model with mandatory Controller human-in-the-loop sign-off prior to distribution.
    """
    run_id = run_metadata.get("run_id", "N/A")
    as_of = run_metadata.get("as_of_date", "N/A")
    if len(exceptions_df) == 0:
        return (
            f"Run {run_id} ({as_of}): Auto-match rate {match_rate_pct:.2f}%. "
            "Zero material exceptions identified across Front-Office blotter and General Ledger feeds."
        )

    total_abs = float(exceptions_df["abs_variance_usd"].sum())
    net_var = float(exceptions_df["variance_usd"].sum())
    total_cnt = len(exceptions_df)

    by_type = (
        exceptions_df.groupby("predicted_break_type", as_index=False)
        .agg(count=("exception_id", "count"), abs_var=("abs_variance_usd", "sum"))
        .sort_values("abs_var", ascending=False)
    )
    top_drivers = []
    for _, row in by_type.head(3).iterrows():
        share = (100.0 * float(row["abs_var"]) / total_abs) if total_abs > 0 else 0.0
        top_drivers.append(
            f"{row['predicted_break_type']} ({int(row['count'])} items, ${float(row['abs_var']):,.2f} / {share:.1f}% of gross variance)"
        )

    by_entity = (
        exceptions_df.groupby("legal_entity", as_index=False)["abs_variance_usd"]
        .sum()
        .sort_values("abs_variance_usd", ascending=False)
        .head(2)
    )
    ent_summary = ", ".join(
        f"{r['legal_entity']} (${float(r['abs_variance_usd']):,.2f})"
        for _, r in by_entity.iterrows()
    )

    t1_cnt = int((exceptions_df["materiality_tier"] == "TIER_1").sum())
    esc_cnt = int((exceptions_df["status"] == "ESCALATED").sum())

    lines = [
        f"EXECUTIVE VARIANCE COMMENTARY — RUN {run_id} (As-Of {as_of})",
        f"- Overall Control Position: Six-pass matching cascade achieved a {match_rate_pct:.2f}% auto-match rate, "
        f"identifying {total_cnt:,} exceptions totaling ${total_abs:,.2f} gross absolute variance (net signed variance: ${net_var:+,.2f}).",
        f"- Primary Variance Drivers: {'; '.join(top_drivers)}.",
        f"- Legal Entity Concentration: Largest gross breaks concentrated in {ent_summary}.",
        f"- Governance & Escalation Posture: {t1_cnt:,} Tier 1 critical breaks and {esc_cnt:,} total escalated items "
        "routed under SLA monitoring with four-eyes closure enforcement above $10,000.",
        "- Control Caveat: This commentary is generated via deterministic rules-based templates; "
        "in regulated production environments, any assistive LLM drafting requires firm-approved tooling and Controller sign-off.",
    ]
    return "\n".join(lines)
