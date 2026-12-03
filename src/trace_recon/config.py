"""Configuration loader and version hashing for audit reproducibility."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


def default_project_root() -> Path:
    """Resolve repository root regardless of current working directory."""
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class TraceConfig:
    project_root: Path
    materiality: dict[str, Any]
    fx_policy: dict[str, Any]
    sla: dict[str, Any]
    config_hash: str

    @property
    def data_dir(self) -> Path:
        return self.project_root / "data"

    @property
    def outputs_dir(self) -> Path:
        return self.project_root / "outputs"


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping in config file: {path}")
    return data


def load_config(config_dir: Path | None = None) -> TraceConfig:
    """Load materiality, FX policy, and SLA configurations with a deterministic SHA-256 hash."""
    root = default_project_root()
    cfg_dir = config_dir or (root / "config")
    materiality = _load_yaml(cfg_dir / "materiality.yaml")
    fx_policy = _load_yaml(cfg_dir / "fx_policy.yaml")
    sla = _load_yaml(cfg_dir / "sla.yaml")

    canonical = json.dumps(
        {"materiality": materiality, "fx_policy": fx_policy, "sla": sla},
        sort_keys=True,
    )
    config_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return TraceConfig(
        project_root=root,
        materiality=materiality,
        fx_policy=fx_policy,
        sla=sla,
        config_hash=config_hash,
    )
