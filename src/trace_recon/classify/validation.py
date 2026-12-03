"""Validation of rules cascade and ML ranker against hidden ground-truth break labels."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd
from sklearn.metrics import classification_report, confusion_matrix


@dataclass
class ValidationReport:
    total_injected_breaks: int
    detected_breaks: int
    detection_recall_pct: float
    false_positives: int
    false_positive_rate_pct: float
    rules_accuracy_pct: float
    ml_accuracy_pct: float
    per_class_metrics: pd.DataFrame
    confusion_matrix_df: pd.DataFrame
    aligned_eval_df: pd.DataFrame


def validate_against_ground_truth(
    exceptions_df: pd.DataFrame,
    truth_df: pd.DataFrame,
    total_clean_trades: int,
) -> ValidationReport:
    """Align classified exceptions against injected ground-truth labels and score recall/precision."""
    if len(truth_df) == 0:
        empty = pd.DataFrame()
        return ValidationReport(0, 0, 100.0, 0, 0.0, 100.0, 100.0, empty, empty, empty)

    truth = truth_df.copy()
    truth["_truth_idx"] = truth.index

    exc = exceptions_df.copy()
    exc["_exc_idx"] = exc.index

    # Match exceptions to ground truth carefully:
    # 1. By trade_id when present (note DUPLICATE_BOOKING truth has gl_entry_id on dup row, so match on gl_entry_id first!)
    matched_truth: set[int] = set()
    matched_exc: set[int] = set()
    aligned_pairs: list[dict[str, str]] = []

    exc_by_gl = {
        str(r["gl_entry_id"]): r
        for r in exc[exc["gl_entry_id"].notna()].to_dict("records")
    }
    exc_by_tid: dict[str, list[dict[str, Any]]] = {}
    for r in exc[exc["trade_id"].notna()].to_dict("records"):
        exc_by_tid.setdefault(str(r["trade_id"]), []).append(r)

    for t_row in truth.to_dict("records"):
        t_i = int(t_row["_truth_idx"])
        t_gl = str(t_row["gl_entry_id"]) if pd.notna(t_row["gl_entry_id"]) else ""
        t_tid = str(t_row["trade_id"]) if pd.notna(t_row["trade_id"]) else ""

        chosen = None
        if t_gl and t_gl in exc_by_gl and int(exc_by_gl[t_gl]["_exc_idx"]) not in matched_exc:
            chosen = exc_by_gl[t_gl]
        elif t_tid and t_tid in exc_by_tid:
            for cand in exc_by_tid[t_tid]:
                if int(cand["_exc_idx"]) not in matched_exc:
                    chosen = cand
                    break

        if chosen is not None:
            matched_truth.add(t_i)
            matched_exc.add(int(chosen["_exc_idx"]))
            aligned_pairs.append(
                {
                    "true_break_type": str(t_row["true_break_type"]),
                    "predicted_rules": str(chosen["predicted_break_type"]),
                    "predicted_ml": str(chosen.get("ml_top1", chosen["predicted_break_type"])),
                }
            )
        else:
            aligned_pairs.append(
                {
                    "true_break_type": str(t_row["true_break_type"]),
                    "predicted_rules": "MISSED_NOT_DETECTED",
                    "predicted_ml": "MISSED_NOT_DETECTED",
                }
            )

    aligned_df = pd.DataFrame(aligned_pairs)
    detected_cnt = len(matched_truth)
    total_injected = len(truth)
    det_recall = round(100.0 * detected_cnt / max(1, total_injected), 3)

    false_positives = int(len(exc) - len(matched_exc))
    fpr = round(100.0 * false_positives / max(1, total_clean_trades), 4)

    det_only = aligned_df[aligned_df["predicted_rules"] != "MISSED_NOT_DETECTED"]
    if len(det_only):
        rules_acc = round(100.0 * float((det_only["true_break_type"] == det_only["predicted_rules"]).mean()), 3)
        ml_acc = round(100.0 * float((det_only["true_break_type"] == det_only["predicted_ml"]).mean()), 3)
        labels = sorted(set(det_only["true_break_type"]) | set(det_only["predicted_rules"]))
        rep_dict = classification_report(
            det_only["true_break_type"],
            det_only["predicted_rules"],
            labels=labels,
            output_dict=True,
            zero_division=0,
        )
        per_class_rows = []
        for lbl in labels:
            m = rep_dict.get(lbl, {})
            per_class_rows.append(
                {
                    "break_type": lbl,
                    "precision": round(float(m.get("precision", 0.0)), 4),
                    "recall": round(float(m.get("recall", 0.0)), 4),
                    "f1_score": round(float(m.get("f1-score", 0.0)), 4),
                    "support": int(m.get("support", 0)),
                }
            )
        per_class_df = pd.DataFrame(per_class_rows)
        cm = confusion_matrix(det_only["true_break_type"], det_only["predicted_rules"], labels=labels)
        cm_df = pd.DataFrame(cm, index=labels, columns=labels)
    else:
        rules_acc = 0.0
        ml_acc = 0.0
        per_class_df = pd.DataFrame()
        cm_df = pd.DataFrame()

    return ValidationReport(
        total_injected_breaks=total_injected,
        detected_breaks=detected_cnt,
        detection_recall_pct=det_recall,
        false_positives=false_positives,
        false_positive_rate_pct=fpr,
        rules_accuracy_pct=rules_acc,
        ml_accuracy_pct=ml_acc,
        per_class_metrics=per_class_df,
        confusion_matrix_df=cm_df,
        aligned_eval_df=aligned_df,
    )
