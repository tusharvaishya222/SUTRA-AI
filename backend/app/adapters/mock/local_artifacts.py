"""Local filesystem adapter implementing ArtifactStore with path-traversal protection."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class LocalArtifactStore:
    """Stores compatibility briefs and ingestion snapshots under a base directory."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, relative_path: str) -> Path:
        candidate = (self.base_dir / relative_path).resolve()
        if self.base_dir != candidate and self.base_dir not in candidate.parents:
            raise ValueError(f"Path traversal rejected: {relative_path}")
        candidate.parent.mkdir(parents=True, exist_ok=True)
        return candidate

    async def save_json(self, relative_path: str, payload: dict[str, Any]) -> str:
        target = self._safe_path(relative_path)
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return str(target)

    async def load_json(self, relative_path: str) -> dict[str, Any] | None:
        target = self._safe_path(relative_path)
        if not target.is_file():
            return None
        return json.loads(target.read_text(encoding="utf-8"))

    async def save_text(self, relative_path: str, content: str) -> str:
        target = self._safe_path(relative_path)
        target.write_text(content, encoding="utf-8")
        return str(target)

    async def load_text(self, relative_path: str) -> str | None:
        target = self._safe_path(relative_path)
        if not target.is_file():
            return None
        return target.read_text(encoding="utf-8")
