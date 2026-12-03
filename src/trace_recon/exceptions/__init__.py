"""Exception management state machine, SLA/aging, and tamper-evident audit trail (Stage 7)."""

from trace_recon.exceptions.audit_trail import AuditChainResult, AuditTrail, verify_audit_chain
from trace_recon.exceptions.workflow import (
    FourEyesViolationError,
    InvalidTransitionError,
    build_exception_register,
    transition_exception,
)

__all__ = [
    "AuditChainResult",
    "AuditTrail",
    "FourEyesViolationError",
    "InvalidTransitionError",
    "build_exception_register",
    "transition_exception",
    "verify_audit_chain",
]
