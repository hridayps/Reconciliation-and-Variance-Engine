"""Shared pytest fixtures for TRACE."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from trace_recon.config import TraceConfig, load_config
from trace_recon.generate import generate_reference_tables


@pytest.fixture()
def trace_cfg() -> TraceConfig:
    return load_config()


@pytest.fixture()
def ref_dir(tmp_path: Path) -> Path:
    r_dir = tmp_path / "reference"
    generate_reference_tables(
        output_dir=r_dir,
        start_date=date(2025, 1, 1),
        end_date=date(2025, 3, 31),
        seed=123,
    )
    return r_dir
