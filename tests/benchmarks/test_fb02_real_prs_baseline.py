"""FB-02 offline baseline on REAL openbao PRs (no Gemini, no spend).

Runs the mock rule-based detector on fixtures/drift/openbao_labeled_prs.jsonl (42 merged PRs
labelled from git evidence; see fixtures/drift/LABELS.md). Records the result instead of
gating on it: this is the honest "before Gemini" number to compare with
test_live_harness.py::test_fb02_real_openbao_prs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.adapters.mock.llm_mock import MockLLMProvider

REPO_ROOT = Path(__file__).resolve().parents[2]
LABELLED = REPO_ROOT / "fixtures" / "drift" / "openbao_labeled_prs.jsonl"


@pytest.mark.benchmark
async def test_fb02_mock_rules_on_real_openbao_prs() -> None:
    if not LABELLED.exists():
        pytest.skip("run scripts/build-drift-labels.py first")
    rows = [
        json.loads(line)
        for line in LABELLED.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert sum(r["expected_drift"] for r in rows) >= 10, "label set should keep >= 10 positives"

    llm = MockLLMProvider()
    tp = fp = tn = fn = 0
    misses = []
    for r in rows:
        res = await llm.classify_pr_drift(
            diff_text=r["diff_text"],
            doc_excerpt=r["doc_excerpt"],
            code_path=r["code_path"],
            doc_path=r["doc_path"],
        )
        pred, exp = res.drift_detected, r["expected_drift"]
        tp += pred and exp
        fp += pred and not exp
        tn += (not pred) and (not exp)
        fn += (not pred) and exp
        if pred != exp:
            misses.append({"pr": r["pr_number"], "subject": r["subject"], "expected": exp})
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    report = {
        "mode": "mock_rules_on_labelled_real_openbao_prs",
        "prs": len(rows),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(2 * precision * recall / max(precision + recall, 1e-9), 4),
        "misses": misses,
    }
    out = REPO_ROOT / "benchmarks" / "output"
    out.mkdir(parents=True, exist_ok=True)
    (out / "fb02_real_prs_mock_baseline.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
