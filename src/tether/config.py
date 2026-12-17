"""Project layout and configuration under .tether/."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

TETHER_DIR = ".tether"

DEFAULT_CONFIG = """\
# tether configuration
# Drift scores run from 0.0 (matches intent) to 1.0 (unrelated to intent).
scope_threshold: 0.2        # pre-push blocks commits whose scope drift is above this
require_intent: true        # pre-push blocks commits with no Intent-Id trailer
block_on_dependencies: true # pre-push blocks commits that add dependencies
"""

PATTERNS_STUB = """\
# Pattern registry (not implemented yet). Each entry is approved or banned.
# - id: no-raw-sql
#   status: banned
#   detect: {regex: "cursor\\\\.execute\\\\(f\\""}
#   instead: "Use the query builder in src/db/query.py"
#   example: src/db/query.py
#   reason: "Raw f-string SQL caused incident INC-123"
patterns: []
"""

OWNERS_STUB = """\
# Ownership areas (not implemented yet), similar to CODEOWNERS.
# areas:
#   - name: webhooks
#     paths: ["src/webhooks/"]
#     owners: ["alice"]
areas: []
"""


@dataclass(frozen=True)
class Config:
    scope_threshold: float = 0.2
    require_intent: bool = True
    block_on_dependencies: bool = True


def tether_dir(root: Path) -> Path:
    return root / TETHER_DIR


def intents_dir(root: Path) -> Path:
    return tether_dir(root) / "intents"


def db_path(root: Path) -> Path:
    return tether_dir(root) / "tether.db"


def is_initialized(root: Path) -> bool:
    return tether_dir(root).is_dir()


def load_config(root: Path) -> Config:
    path = tether_dir(root) / "config.yaml"
    if not path.exists():
        return Config()
    data = yaml.safe_load(path.read_text()) or {}
    return Config(
        scope_threshold=float(data.get("scope_threshold", 0.2)),
        require_intent=bool(data.get("require_intent", True)),
        block_on_dependencies=bool(data.get("block_on_dependencies", True)),
    )
