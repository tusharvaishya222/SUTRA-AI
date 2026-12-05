"""Unit tests for the deterministic OpenBao PR-drift corpus mutator."""

from __future__ import annotations

import importlib.util
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MUTATOR_PATH = REPO_ROOT / "fixtures" / "synthetic-enterprise" / "pr_drift_mutator.py"


def _load_mutator():
    spec = importlib.util.spec_from_file_location("pr_drift_mutator", MUTATOR_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["pr_drift_mutator"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_pr_drift_corpus_counts_and_determinism() -> None:
    mutator = _load_mutator()
    openbao_dir = REPO_ROOT / ".cache" / "openbao-repo"

    corpus_a = mutator.generate_pr_drift_corpus(openbao_dir, seed=42)
    corpus_b = mutator.generate_pr_drift_corpus(openbao_dir, seed=42)

    assert len(corpus_a) == 100
    assert corpus_a == corpus_b

    counts = Counter(item["category"] for item in corpus_a)
    assert counts["true_drift"] == 35
    assert counts["benign_refactor"] == 40
    assert counts["synced_update"] == 15
    assert counts["stress_edge"] == 10

    for item in corpus_a:
        assert item["diff_text"]
        assert "internal/builtin/" in item["code_path"]
        assert "website/content/docs/secrets/" in item["doc_path"]
