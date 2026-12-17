"""Path matching shared by intent scopes and the pattern registry.

Rules, for repo-relative POSIX paths:
  * an entry with no glob characters matches that exact path, or anything under it
    when it names a directory ("src/webhooks" or "src/webhooks/")
  * "*" matches within one path segment, "?" one character, "[...]" a set
  * "**" matches any number of segments, including none ("src/**/*.py" matches
    both "src/a.py" and "src/a/b/c.py")
"""

from __future__ import annotations

import re
from functools import lru_cache

GLOB_CHARS = set("*?[")


def is_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in GLOB_CHARS)


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if pattern.startswith("**", i):
                i += 2
                if i < n and pattern[i] == "/":
                    i += 1
                    out.append("(?:.*/)?")  # zero or more whole segments
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "[":
            end = pattern.find("]", i + 1)
            if end == -1:
                out.append(re.escape(ch))
            else:
                body = pattern[i + 1:end]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append(f"[{body}]")
                i = end
        else:
            out.append(re.escape(ch))
        i += 1
    return re.compile("".join(out) + r"\Z")


def match(path: str, pattern: str) -> bool:
    pattern = pattern.strip()
    if not pattern:
        return False
    if is_glob(pattern):
        return _compile(pattern).match(path) is not None
    normalized = pattern.rstrip("/")
    return path == normalized or path.startswith(normalized + "/")


def match_any(path: str, patterns: list[str]) -> bool:
    return any(match(path, p) for p in patterns)
