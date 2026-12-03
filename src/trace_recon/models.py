"""Core domain enumerations and data models for TRACE."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any


class AssetClass(StrEnum):
    FX_FORWARD = "FX_FORWARD"
    BOND = "BOND"
    EQUITY = "EQUITY"
    SWAP = "SWAP"
    LOAN = "LOAN"


class BreakType(StrEnum):
    NONE = "NONE"
    TIMING_CUTOFF = "TIMING_CUTOFF"
    FX_RATE_MISMATCH = "FX_RATE_MISMATCH"
    MISSING_BOOKING = "MISSING_BOOKING"
    DUPLICATE_BOOKING = "DUPLICATE_BOOKING"
    AMEND_CANCEL_REBOOK = "AMEND_CANCEL_REBOOK"
    ROUNDING_PRECISION = "ROUNDING_PRECISION"
    SIGN_ERROR = "SIGN_ERROR"
    MAPPING_ERROR = "MAPPING_ERROR"
    STALE_PRICE = "STALE_PRICE"
    FAT_FINGER = "FAT_FINGER"
    MANY_TO_ONE = "MANY_TO_ONE"
    UNKNOWN = "UNKNOWN"


class MatchPass(StrEnum):
    PASS_1_EXACT = "PASS_1_EXACT"
    PASS_2_COMPOSITE = "PASS_2_COMPOSITE"
    PASS_3_TOLERANCE = "PASS_3_TOLERANCE"
    PASS_4_FUZZY = "PASS_4_FUZZY"
    PASS_5_AGGREGATION = "PASS_5_AGGREGATION"
    PASS_6_UNMATCHED = "PASS_6_UNMATCHED"


class MaterialityTier(StrEnum):
    TIER_1 = "TIER_1"
    TIER_2 = "TIER_2"
    TIER_3 = "TIER_3"
    TIER_4 = "TIER_4"
    CLEAN = "CLEAN"


class ExceptionStatus(StrEnum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    PENDING_INFO = "PENDING_INFO"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class DQSeverity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    INFO = "INFO"


@dataclass(frozen=True)
class IngestionControlTotal:
    source_name: str
    row_count: int
    quarantined_count: int
    total_local_amount: float
    total_abs_local_amount: float
    schema_passed: bool
    ingested_at: str
    file_hash: str


@dataclass(frozen=True)
class DQCheckResult:
    check_id: str
    name: str
    category: str
    description: str
    severity: DQSeverity
    passed: bool
    failed_count: int
    total_count: int
    details: str = ""


@dataclass
class ExceptionRecord:
    exception_id: str
    run_id: str
    recon_date: date
    trade_id: str | None
    gl_entry_id: str | None
    match_pass: str
    asset_class: str
    legal_entity: str
    book: str
    predicted_break_type: str
    ml_top_suggestions: list[dict[str, Any]] = field(default_factory=list)
    amount_blotter_usd: float = 0.0
    amount_gl_usd: float = 0.0
    variance_usd: float = 0.0
    abs_variance_usd: float = 0.0
    variance_pct: float = 0.0
    materiality_tier: str = MaterialityTier.TIER_4.value
    severity: str = "LOW"
    assigned_owner: str = "Risk Controllers - Triage Queue"
    created_date: date = field(default_factory=date.today)
    sla_due_date: date = field(default_factory=date.today)
    aging_days: int = 0
    aging_bucket: str = "0-1d"
    status: ExceptionStatus = ExceptionStatus.OPEN
    resolution_notes: str = ""
    preparer: str | None = None
    approver: str | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
