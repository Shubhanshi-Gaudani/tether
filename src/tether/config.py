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
block_on_patterns: true     # pre-push blocks commits that add banned patterns
share_overrides: true       # overrides are pushed to the remote as git notes
"""

PATTERNS_STUB = """\
# Pattern registry: approved patterns to copy, banned patterns to stop spreading.
# Banned patterns need a regex (Python syntax, matched per line). `paths` is
# optional and takes globs; without it the pattern applies to every file.
# After adding a banned pattern, run `tether ratchet --update` to record today's
# count. From then on the count can only go down.
#
# patterns:
#   - id: no-fstring-sql
#     status: banned
#     regex: 'execute\\(f"'
#     paths: ["src/**/*.py"]
#     instead: "Use parameterized queries via db.query()"
#     example: src/db/query.py
#     reason: "f-string SQL is an injection risk"
#   - id: logging
#     status: approved
#     example: src/app/log.py
#     reason: "Use the shared logger, not print()"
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
    block_on_patterns: bool = True
    share_overrides: bool = True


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
        block_on_patterns=bool(data.get("block_on_patterns", True)),
        share_overrides=bool(data.get("share_overrides", True)),
    )
