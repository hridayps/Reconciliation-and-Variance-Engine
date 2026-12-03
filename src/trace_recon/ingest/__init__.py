"""Ingestion and data contract enforcement layer (Stage 1)."""

from trace_recon.ingest.contracts import IngestionResult, ingest_feeds

__all__ = ["IngestionResult", "ingest_feeds"]
