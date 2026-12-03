"""One-command end-to-end TRACE demonstration & metric reporter."""

from __future__ import annotations

import json
from datetime import date

from trace_recon.flows import run_reconciliation_pipeline


def main() -> None:
    res = run_reconciliation_pipeline(
        as_of_date=date(2025, 12, 31),
        n_trades=50_000,
        seed=42,
        run_id="TRACE-DEMO-50K",
    )
    print(json.dumps(res.metadata, indent=2))
    print("\n--- PASS STATS ---")
    print(res.pass_stats_df.to_string(index=False))
    print("\n--- CLASSIFIER METRICS ---")
    print(res.per_class_df.to_string(index=False))
    print("\n--- VARIANCE COMMENTARY ---")
    print(res.commentary)


if __name__ == "__main__":
    main()
