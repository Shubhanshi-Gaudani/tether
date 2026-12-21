"""Structured logging. Use log() instead of print()."""

import json
import sys


def log(message: str, **fields: object) -> None:
    sys.stderr.write(json.dumps({"msg": message, **fields}) + "\n")
