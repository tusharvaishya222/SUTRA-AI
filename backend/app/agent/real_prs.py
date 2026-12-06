"""Hand-labelled merged openbao/openbao PRs (fixtures/drift) that the console can replay.

Read-only: rows were built offline from a local clone by scripts/build-drift-labels.py.
Replaying one runs Sutra's drift check on the stored diff; nothing is sent to GitHub.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

UPSTREAM_COMMIT_URL = "https://github.com/openbao/openbao/commit/{sha}"


@lru_cache(maxsize=4)
def _load(path_str: str) -> tuple[dict[str, Any], ...]:
    path = Path(path_str)
    if not path.is_file():
        return ()
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return tuple(rows)


def load_labelled_prs(path: str) -> tuple[dict[str, Any], ...]:
    return _load(str(Path(path).resolve()))


def summarize(row: dict[str, Any]) -> dict[str, Any]:
    """Public, diff-free view of one labelled PR."""
    sha = str(row["commit_sha"])
    return {
        "commit_sha": sha,
        "short_sha": sha[:9],
        "pr_number": int(row.get("pr_number") or 0),
        "subject": str(row.get("subject", "")),
        "merged": str(row.get("merged", "")),
        "area": str(row.get("connector", "")),
        "expected_drift": bool(row.get("expected_drift")),
        "category": str(row.get("category", "")),
        "evidence": str(row.get("evidence", "")),
        "commit_url": UPSTREAM_COMMIT_URL.format(sha=sha),
    }


def find_by_sha(rows: tuple[dict[str, Any], ...], sha: str) -> dict[str, Any] | None:
    sha = sha.strip().lower()
    if len(sha) < 7:
        return None
    for row in rows:
        if str(row["commit_sha"]).lower().startswith(sha):
            return row
    return None


def verdict(expected_drift: bool, detected: bool) -> str:
    if expected_drift and detected:
        return "caught"
    if expected_drift and not detected:
        return "missed"
    if detected:
        return "false_alarm"
    return "correctly_clear"
