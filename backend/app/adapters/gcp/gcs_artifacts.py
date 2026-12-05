"""Google Cloud Storage adapter implementing ArtifactStore."""

from __future__ import annotations

import asyncio
import json
from pathlib import PurePosixPath
from typing import Any


class GCSArtifactStore:
    """Stores verified compatibility briefs and repo snapshots in Google Cloud Storage."""

    def __init__(self, bucket_name: str, client: Any | None = None) -> None:
        cleaned = bucket_name.removeprefix("gs://").strip("/")
        self.bucket_name = cleaned
        self._client = client

    def _get_bucket(self) -> Any:
        if self._client is None:
            from google.cloud import storage

            self._client = storage.Client()
        return self._client.bucket(self.bucket_name)

    def _safe_blob_name(self, relative_path: str) -> str:
        norm = relative_path.replace("\\", "/")
        if norm.startswith("/") or ".." in PurePosixPath(norm).parts:
            raise ValueError(f"Path traversal rejected: {relative_path}")
        return norm

    async def save_json(self, relative_path: str, payload: dict[str, Any]) -> str:
        return await self.save_text(
            relative_path, json.dumps(payload, indent=2, ensure_ascii=False)
        )

    async def load_json(self, relative_path: str) -> dict[str, Any] | None:
        raw = await self.load_text(relative_path)
        if raw is None:
            return None
        return json.loads(raw)

    async def save_text(self, relative_path: str, content: str) -> str:
        blob_name = self._safe_blob_name(relative_path)

        def _upload() -> str:
            blob = self._get_bucket().blob(blob_name)
            blob.upload_from_string(content, content_type="application/json")
            return f"gs://{self.bucket_name}/{blob_name}"

        return await asyncio.to_thread(_upload)

    async def load_text(self, relative_path: str) -> str | None:
        blob_name = self._safe_blob_name(relative_path)

        def _download() -> str | None:
            blob = self._get_bucket().blob(blob_name)
            if not blob.exists():
                return None
            return blob.download_as_text(encoding="utf-8")

        return await asyncio.to_thread(_download)
