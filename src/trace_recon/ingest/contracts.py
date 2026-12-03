"""Schema contracts, quarantine handling, and ingestion control totals."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaErrors

from trace_recon.models import IngestionControlTotal

BLOTTER_SCHEMA = pa.DataFrameSchema(
    columns={
        "trade_id": pa.Column(str, nullable=False),
        "parent_trade_id": pa.Column(str, nullable=False),
        "version": pa.Column(int, pa.Check.ge(1), nullable=False, coerce=True),
        "book": pa.Column(str, nullable=False),
        "desk": pa.Column(str, nullable=False),
        "legal_entity": pa.Column(str, nullable=False),
        "counterparty_lei": pa.Column(str, nullable=False),
        "counterparty_name": pa.Column(str, nullable=False),
        "instrument_id": pa.Column(str, nullable=False),
        "asset_class": pa.Column(
            str,
            pa.Check.isin(["FX_FORWARD", "BOND", "EQUITY", "SWAP", "LOAN"]),
            nullable=False,
        ),
        "side": pa.Column(str, pa.Check.isin(["BUY", "SELL"]), nullable=False),
        "trade_date": pa.Column(str, nullable=False),
        "value_date": pa.Column(str, nullable=False),
        "settle_date": pa.Column(str, nullable=False),
        "notional": pa.Column(float, pa.Check.gt(0.0), nullable=False, coerce=True),
        "currency": pa.Column(str, pa.Check.str_length(3, 3), nullable=False),
        "price": pa.Column(float, pa.Check.gt(0.0), nullable=False, coerce=True),
        "mtm_local": pa.Column(float, nullable=False, coerce=True),
        "status": pa.Column(str, pa.Check.isin(["NEW", "AMEND", "CANCEL"]), nullable=False),
        "booking_timestamp": pa.Column(str, nullable=False),
        "trader_id": pa.Column(str, nullable=False),
    },
    strict=False,
    coerce=True,
)

GL_SCHEMA = pa.DataFrameSchema(
    columns={
        "gl_entry_id": pa.Column(str, nullable=False),
        "source_trade_ref": pa.Column(str, nullable=False),
        "account_code": pa.Column(str, nullable=False, coerce=True),
        "legal_entity": pa.Column(str, nullable=False),
        "posting_date": pa.Column(str, nullable=False),
        "amount_local": pa.Column(float, nullable=False, coerce=True),
        "currency": pa.Column(str, pa.Check.str_length(3, 3), nullable=False),
        "amount_usd": pa.Column(float, nullable=False, coerce=True),
        "fx_rate_used": pa.Column(float, pa.Check.gt(0.0), nullable=False, coerce=True),
        "fx_rate_source": pa.Column(str, nullable=False),
        "feed_timestamp": pa.Column(str, nullable=False),
        "batch_id": pa.Column(str, nullable=False),
        "counterparty_name": pa.Column(str, nullable=False),
    },
    strict=False,
    coerce=True,
)


@dataclass
class IngestionResult:
    blotter_df: pd.DataFrame
    gl_df: pd.DataFrame
    blotter_control: IngestionControlTotal
    gl_control: IngestionControlTotal
    quarantine_records: list[dict[str, Any]]
    manifest: dict[str, Any] | None


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _load_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".parquet":
        return pd.read_parquet(path)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype={"account_code": str})
    raise ValueError(f"Unsupported file format: {path}")


def _validate_and_quarantine(
    df: pd.DataFrame,
    schema: pa.DataFrameSchema,
    source_name: str,
    quarantine_dir: Path | None,
) -> tuple[pd.DataFrame, pd.DataFrame, bool, list[dict[str, Any]]]:
    """Validate dataframe with Pandera; isolate failing rows to quarantine if row-level errors occur."""
    quarantine_log: list[dict[str, Any]] = []
    try:
        validated = schema.validate(df, lazy=True)
        return validated, pd.DataFrame(columns=df.columns), True, quarantine_log
    except SchemaErrors as exc:
        bad_indices: set[int] = set()
        if exc.failure_cases is not None and "index" in exc.failure_cases.columns:
            for idx_val in exc.failure_cases["index"].dropna().tolist():
                if isinstance(idx_val, (int, float)):
                    bad_indices.add(int(idx_val))

        if not bad_indices:
            # Structural schema failure (e.g., missing required column)
            quarantine_log.append(
                {
                    "source": source_name,
                    "error_type": "STRUCTURAL_CONTRACT_FAILURE",
                    "details": str(exc.failure_cases.head(10).to_dict(orient="records")),
                }
            )
            return pd.DataFrame(columns=df.columns), df, False, quarantine_log

        bad_mask = df.index.isin(bad_indices)
        quarantined_df = df.loc[bad_mask].copy()
        clean_df = df.loc[~bad_mask].copy()
        clean_df = schema.validate(clean_df, lazy=True)

        quarantine_log.append(
            {
                "source": source_name,
                "error_type": "ROW_CONTRACT_VIOLATION",
                "quarantined_rows": int(len(quarantined_df)),
                "sample_cases": exc.failure_cases.head(10).to_dict(orient="records"),
            }
        )
        if quarantine_dir is not None and len(quarantined_df) > 0:
            quarantine_dir.mkdir(parents=True, exist_ok=True)
            quarantined_df.to_parquet(quarantine_dir / f"quarantine_{source_name}.parquet", index=False)

        return clean_df, quarantined_df, False, quarantine_log


def ingest_feeds(
    blotter_path: Path,
    gl_path: Path,
    manifest_path: Path | None = None,
    quarantine_dir: Path | None = None,
) -> IngestionResult:
    """Load Front-Office blotter and GL feed, enforce schema contracts, and record control totals."""
    raw_blotter = _load_table(blotter_path)
    raw_gl = _load_table(gl_path)

    if "account_code" in raw_gl.columns:
        raw_gl["account_code"] = raw_gl["account_code"].astype(str)

    clean_blotter, q_blotter, blotter_ok, q_log_b = _validate_and_quarantine(
        raw_blotter, BLOTTER_SCHEMA, "front_office_blotter", quarantine_dir
    )
    clean_gl, q_gl, gl_ok, q_log_g = _validate_and_quarantine(
        raw_gl, GL_SCHEMA, "general_ledger_feed", quarantine_dir
    )

    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    blotter_ctrl = IngestionControlTotal(
        source_name="front_office_blotter",
        row_count=int(len(clean_blotter)),
        quarantined_count=int(len(q_blotter)),
        total_local_amount=round(float(clean_blotter["mtm_local"].sum()), 2) if len(clean_blotter) else 0.0,
        total_abs_local_amount=round(float(clean_blotter["mtm_local"].abs().sum()), 2) if len(clean_blotter) else 0.0,
        schema_passed=blotter_ok,
        ingested_at=now_iso,
        file_hash=_file_hash(blotter_path),
    )
    gl_ctrl = IngestionControlTotal(
        source_name="general_ledger_feed",
        row_count=int(len(clean_gl)),
        quarantined_count=int(len(q_gl)),
        total_local_amount=round(float(clean_gl["amount_local"].sum()), 2) if len(clean_gl) else 0.0,
        total_abs_local_amount=round(float(clean_gl["amount_local"].abs().sum()), 2) if len(clean_gl) else 0.0,
        schema_passed=gl_ok,
        ingested_at=now_iso,
        file_hash=_file_hash(gl_path),
    )

    manifest = None
    if manifest_path is not None and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    all_q_logs = q_log_b + q_log_g
    if quarantine_dir is not None and all_q_logs:
        quarantine_dir.mkdir(parents=True, exist_ok=True)
        (quarantine_dir / "quarantine_log.json").write_text(json.dumps(all_q_logs, indent=2, default=str), encoding="utf-8")

    return IngestionResult(
        blotter_df=clean_blotter.reset_index(drop=True),
        gl_df=clean_gl.reset_index(drop=True),
        blotter_control=blotter_ctrl,
        gl_control=gl_ctrl,
        quarantine_records=all_q_logs,
        manifest=manifest,
    )
