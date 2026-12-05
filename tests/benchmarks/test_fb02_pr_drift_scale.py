"""FB-02 Benchmark: PR-Drift Detection at Scale (100 OpenBao PRs + 50 Concurrent Webhooks)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
MUTATOR_PATH = REPO_ROOT / "fixtures" / "synthetic-enterprise" / "pr_drift_mutator.py"


def _load_mutator():
    spec = importlib.util.spec_from_file_location("pr_drift_mutator_fb02", MUTATOR_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pr_drift_mutator_fb02"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.benchmark
async def test_fb02_pr_drift_100_prs_and_50_concurrent_webhooks(tmp_path: Path) -> None:
    mutator = _load_mutator()
    corpus = mutator.generate_pr_drift_corpus(REPO_ROOT / ".cache" / "openbao-repo", seed=42)
    assert len(corpus) == 100

    db_file = tmp_path / "fb02.db"
    container = build_container(
        settings=Settings(
            sutra_env="mock",
            database_url=str(db_file),
            max_daily_drift_llm_calls=500,
        ),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    await container.store.initialize()

    tp = fp = tn = fn = 0
    costs: list[float] = []
    t_start = time.perf_counter()

    for case in corpus:
        res = await container.knowledge_builder.analyze_pr_event(
            pr_number=case["pr_number"],
            commit_sha=case["commit_sha"],
            connector=case["connector"],
            code_path=case["code_path"],
            doc_path=case["doc_path"],
            diff_text=case["diff_text"],
            doc_excerpt=case["doc_excerpt"],
        )
        costs.append(float(res["estimated_cost_inr"]))
        pred = bool(res["drift_detected"])
        expected = bool(case["expected_drift"])
        if pred and expected:
            tp += 1
        elif pred and not expected:
            fp += 1
        elif not pred and not expected:
            tn += 1
        else:
            fn += 1

    elapsed_sec = max(time.perf_counter() - t_start, 0.001)
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    f1 = (2 * precision * recall) / max(precision + recall, 1e-9)
    fpr = fp / max(fp + tn, 1)
    avg_cost_inr = sum(costs) / len(costs)

    assert precision >= 0.90, f"Precision too low: {precision:.3f}"
    assert recall >= 0.92, f"Recall too low: {recall:.3f}"
    assert f1 >= 0.91, f"F1 too low: {f1:.3f}"
    assert fpr <= 0.08, f"FPR too high: {fpr:.3f}"
    assert avg_cost_inr <= 5.0, f"Avg cost > ₹5/PR: {avg_cost_inr:.2f}"

    # Concurrency & Idempotency Burst: 50 concurrent PR webhooks + 20 duplicate replays
    burst_db = tmp_path / "fb02_burst.db"
    burst_container = build_container(
        settings=Settings(
            sutra_env="mock",
            database_url=str(burst_db),
            max_daily_drift_llm_calls=500,
        ),
        db_path=burst_db,
        artifact_dir=tmp_path / "artifacts_burst",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    await burst_container.store.initialize()
    app = create_app(container=burst_container)

    burst_cases = corpus[:50] + corpus[:20]  # 50 unique + 20 duplicate (pr_number, commit_sha)
    expected_unique_drifts = sum(1 for c in corpus[:50] if c["expected_drift"])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://webhook-test"
    ) as client:
        responses = await asyncio.gather(
            *[
                client.post(
                    "/api/webhooks/github/pr",
                    json={
                        "pr_number": c["pr_number"],
                        "commit_sha": c["commit_sha"],
                        "connector": c["connector"],
                        "code_path": c["code_path"],
                        "doc_path": c["doc_path"],
                        "diff_text": c["diff_text"],
                        "doc_excerpt": c["doc_excerpt"],
                    },
                )
                for c in burst_cases
            ]
        )

    assert all(r.status_code == 200 for r in responses)
    stored_alerts = await burst_container.store.list_drift_alerts()
    assert len(stored_alerts) == expected_unique_drifts

    report_dir = REPO_ROOT / "benchmarks" / "output"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "fb02_drift_scale_report.json"
    report = {
        "corpus_size": len(corpus),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "fpr": round(fpr, 4),
        "avg_cost_inr": round(avg_cost_inr, 2),
        "elapsed_sec": round(elapsed_sec, 4),
        "concurrent_webhooks_sent": len(burst_cases),
        "unique_drift_alerts_persisted": len(stored_alerts),
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
