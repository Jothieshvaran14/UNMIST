"""Bounded evaluation of author-supplied regular expressions.

``re`` has no timeout and holds the interpreter lock while it matches, so one
pattern with catastrophic backtracking (``^(a+)+$``) would freeze every request
served by the process. Matching happens in a short-lived child process instead,
which can be killed.

Unlike the code sandbox, the child only ever runs the fixed program below. The
pattern and the text reach it as data on stdin.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Optional

# Wall-clock bound. It is looser than the child's own one-second CPU limit so
# that a busy host is not mistaken for a runaway pattern.
TIMEOUT_SECONDS = 3.0

_TOO_EXPENSIVE = "Regex pattern was too expensive to evaluate"

_PROGRAM = """
import json, re, sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024,) * 2)
except ImportError:
    pass  # not POSIX: the parent's wall-clock timeout still applies
pattern, text = json.load(sys.stdin)
try:
    match = re.search(pattern, text, re.MULTILINE)
except (re.error, TypeError, OverflowError, RecursionError):
    result = {"invalid": True}
else:
    result = {"span": match and match.span()}
json.dump(result, sys.stdout)
"""


class PatternError(Exception):
    """The pattern is invalid, or too expensive to evaluate."""


def search(pattern: object, text: str) -> Optional[tuple[int, int]]:
    """Return the span of the first match of ``pattern`` in ``text``, if any."""
    try:
        completed = subprocess.run(
            [sys.executable, "-I", "-S", "-c", _PROGRAM],
            input=json.dumps([pattern, text]),
            capture_output=True,
            text=True,
            env={},
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise PatternError(_TOO_EXPENSIVE) from exc
    if completed.returncode != 0:
        # Killed by its CPU or memory limit.
        raise PatternError(_TOO_EXPENSIVE)
    result = json.loads(completed.stdout)
    if result.get("invalid"):
        raise PatternError("Invalid regex pattern")
    span = result["span"]
    return (span[0], span[1]) if span else None
