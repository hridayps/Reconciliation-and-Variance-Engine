"""Synthetic and real-anchored data generation for TRACE."""

from trace_recon.generate.reference import generate_reference_tables
from trace_recon.generate.synthetic import generate_synthetic_feeds

__all__ = ["generate_reference_tables", "generate_synthetic_feeds"]
