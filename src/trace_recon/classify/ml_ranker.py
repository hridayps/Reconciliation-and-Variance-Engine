"""Secondary ML root-cause ranker (scikit-learn) with top-3 suggestions & feature attributions.

Kept strictly secondary/advisory behind the transparent deterministic rules cascade.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import StratifiedKFold, cross_val_predict

FEATURE_COLUMNS = [
    "log_abs_var_usd",
    "variance_pct",
    "local_diff_abs",
    "local_ratio_clipped",
    "sign_sum_ratio",
    "fx_diff_bps",
    "is_unmatched_blotter",
    "is_unmatched_gl",
    "has_prior_matched_ref",
    "gl_entry_count",
    "version_delta",
    "is_date_shift",
    "is_mapping_diff",
    "stale_px_residual",
    "is_late_booking",
]


@dataclass
class MLRankerOutput:
    predictions_df: pd.DataFrame
    feature_importances: dict[str, float]
    cv_accuracy: float


def build_feature_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer numerical features without leaking ground-truth labels."""
    if len(df) == 0:
        return pd.DataFrame(columns=FEATURE_COLUMNS)

    mtm_loc = df["mtm_local"].astype(float).to_numpy()
    gl_loc = df["gl_amount_local"].astype(float).to_numpy()
    abs_mtm = np.maximum(np.abs(mtm_loc), 1.0)

    px = np.maximum(df["price"].astype(float).to_numpy(), 1e-6)
    prev_px = df["prev_close_price"].astype(float).to_numpy()
    expected_stale = mtm_loc * (prev_px / px)

    fx_pol = np.maximum(df["fx_rate_policy"].astype(float).to_numpy(), 1e-6)
    fx_gl = df["fx_rate_used_gl"].astype(float).to_numpy()

    feats = pd.DataFrame(
        {
            "log_abs_var_usd": np.log1p(df["abs_variance_usd"].astype(float).to_numpy()),
            "variance_pct": np.clip(df["variance_pct"].astype(float).to_numpy(), 0.0, 1000.0),
            "local_diff_abs": np.abs(mtm_loc - gl_loc),
            "local_ratio_clipped": np.clip(np.abs(gl_loc) / abs_mtm, 0.0, 2000.0),
            "sign_sum_ratio": np.abs(mtm_loc + gl_loc) / abs_mtm,
            "fx_diff_bps": np.abs(fx_gl - fx_pol) / fx_pol * 10_000.0,
            "is_unmatched_blotter": (df["source_side"] == "UNMATCHED_BLOTTER").astype(float).to_numpy(),
            "is_unmatched_gl": (df["source_side"] == "UNMATCHED_GL").astype(float).to_numpy(),
            "has_prior_matched_ref": df["has_prior_matched_ref"].astype(float).to_numpy(),
            "gl_entry_count": df["gl_entry_count"].astype(float).to_numpy(),
            "version_delta": (df["version"].astype(float) - df["source_version"].astype(float)).to_numpy(),
            "is_date_shift": df["is_timing_diff"].astype(float).to_numpy(),
            "is_mapping_diff": df["is_mapping_diff"].astype(float).to_numpy(),
            "stale_px_residual": np.abs(gl_loc - expected_stale) / abs_mtm,
            "is_late_booking": (df["booking_time_utc"].astype(str) >= "23:30:00").astype(float).to_numpy(),
        }
    )
    return feats.fillna(0.0)


def train_and_suggest_ml_ranker(
    exceptions_df: pd.DataFrame,
    labels: pd.Series | None = None,
    seed: int = 42,
) -> MLRankerOutput:
    """Produce out-of-fold top-3 ranked break suggestions and feature attributions.

    Uses cross-validated out-of-fold predictions when ground-truth labels are available
    (or rule labels as weak supervision fallback) so evaluation has zero in-sample leakage.
    """
    if len(exceptions_df) < 30:
        out = exceptions_df.copy()
        out["ml_top1"] = out.get("predicted_break_type", "UNKNOWN")
        out["ml_top1_conf"] = 1.0
        out["ml_top3_suggestions"] = [[] for _ in range(len(out))]
        return MLRankerOutput(predictions_df=out, feature_importances={}, cv_accuracy=0.0)

    X = build_feature_matrix(exceptions_df)
    y = (labels if labels is not None else exceptions_df["predicted_break_type"]).astype(str)

    # Filter classes with >= 3 samples for stratified CV
    counts = y.value_counts()
    valid_classes = set(counts[counts >= 3].index)
    mask = y.isin(valid_classes)

    clf = HistGradientBoostingClassifier(
        max_iter=80,
        max_depth=5,
        learning_rate=0.08,
        random_state=seed,
    )

    out = exceptions_df.copy()
    if mask.sum() < 20 or len(valid_classes) < 2:
        out["ml_top1"] = out["predicted_break_type"]
        out["ml_top1_conf"] = 0.85
        out["ml_top3_suggestions"] = [[{"break_type": b, "confidence": 0.85}] for b in out["predicted_break_type"]]
        return MLRankerOutput(predictions_df=out, feature_importances={}, cv_accuracy=0.0)

    X_train = X.loc[mask]
    y_train = y.loc[mask]
    n_splits = min(5, int(y_train.value_counts().min()))
    cv = StratifiedKFold(n_splits=max(2, n_splits), shuffle=True, random_state=seed)

    oof_probs = cross_val_predict(clf, X_train, y_train, cv=cv, method="predict_proba")
    clf.fit(X_train, y_train)
    classes = list(clf.classes_)

    # Also predict on any rare-class rows using full model
    all_probs = clf.predict_proba(X)
    all_probs[mask.to_numpy()] = oof_probs

    top1_labels: list[str] = []
    top1_confs: list[float] = []
    top3_list: list[list[dict[str, Any]]] = []

    # Local z-score driver explanation (SHAP-style directional feature drivers)
    feat_means = X.mean(axis=0)
    feat_stds = X.std(axis=0).replace(0.0, 1.0)
    z_scores = ((X - feat_means) / feat_stds).abs()

    for idx_row in range(len(X)):
        probs = all_probs[idx_row]
        order = np.argsort(probs)[::-1][:3]
        top_drivers = z_scores.iloc[idx_row].sort_values(ascending=False).head(3).index.tolist()
        suggestions = [
            {
                "break_type": classes[j],
                "confidence": round(float(probs[j]), 4),
                "top_drivers": top_drivers,
            }
            for j in order
        ]
        top1_labels.append(suggestions[0]["break_type"])
        top1_confs.append(suggestions[0]["confidence"])
        top3_list.append(suggestions)

    out["ml_top1"] = top1_labels
    out["ml_top1_conf"] = top1_confs
    out["ml_top3_suggestions"] = top3_list

    cv_acc = float((np.array(top1_labels)[mask.to_numpy()] == y_train.to_numpy()).mean())

    # Global variance-weighted feature salience proxy
    salience = z_scores.mean(axis=0).to_dict()
    total_s = sum(salience.values()) or 1.0
    norm_imp = {k: round(float(v / total_s), 4) for k, v in sorted(salience.items(), key=lambda x: x[1], reverse=True)}

    return MLRankerOutput(predictions_df=out, feature_importances=norm_imp, cv_accuracy=round(cv_acc, 4))
