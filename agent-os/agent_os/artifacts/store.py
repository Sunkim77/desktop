"""Content-addressed artifact storage. Local filesystem backend for development;
an S3-compatible adapter interface for production. Large bytes never live in
graph state — state references artifacts by id/uri only.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agent_os.observability.clock import new_id


class ArtifactMeta(BaseModel):
    id: str
    tenant_id: str
    run_id: str | None
    name: str
    mime_type: str
    content_hash: str
    size_bytes: int
    uri: str
    version: int = 1
    provenance: dict[str, Any] = {}


class ArtifactStore(ABC):
    @abstractmethod
    async def put(
        self,
        *,
        tenant_id: str,
        run_id: str | None,
        name: str,
        data: bytes,
        mime_type: str = "application/octet-stream",
        provenance: dict[str, Any] | None = None,
    ) -> ArtifactMeta: ...

    @abstractmethod
    async def get_bytes(self, meta: ArtifactMeta) -> bytes: ...


class LocalArtifactStore(ArtifactStore):
    """Stores bytes under ``root/tenant/<hash>``. Content-addressed and immutable."""

    def __init__(self, root: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, tenant_id: str, content_hash: str) -> Path:
        d = self.root / tenant_id
        d.mkdir(parents=True, exist_ok=True)
        return d / content_hash

    async def put(
        self,
        *,
        tenant_id: str,
        run_id: str | None,
        name: str,
        data: bytes,
        mime_type: str = "application/octet-stream",
        provenance: dict[str, Any] | None = None,
    ) -> ArtifactMeta:
        content_hash = "sha256:" + hashlib.sha256(data).hexdigest()
        path = self._path(tenant_id, content_hash.split(":", 1)[1])
        if not path.exists():  # immutable: identical content is written once
            path.write_bytes(data)
        return ArtifactMeta(
            id=new_id(),
            tenant_id=tenant_id,
            run_id=run_id,
            name=name,
            mime_type=mime_type,
            content_hash=content_hash,
            size_bytes=len(data),
            uri=f"file://{path.resolve()}",
            provenance=provenance or {},
        )

    async def get_bytes(self, meta: ArtifactMeta) -> bytes:
        path = self._path(meta.tenant_id, meta.content_hash.split(":", 1)[1])
        return path.read_bytes()


class S3ArtifactStore(ArtifactStore):
    """S3-compatible adapter.

    OPTIONAL ADAPTER — requires boto3 and a reachable bucket; not exercised in the
    offline suite. Construction validates config only; real I/O needs credentials.
    """

    def __init__(self, bucket: str, endpoint_url: str | None = None) -> None:
        self.bucket = bucket
        self.endpoint_url = endpoint_url

    def _client(self) -> Any:  # pragma: no cover - requires external infra
        import boto3

        return boto3.client("s3", endpoint_url=self.endpoint_url)

    async def put(  # pragma: no cover - requires external infra
        self,
        *,
        tenant_id: str,
        run_id: str | None,
        name: str,
        data: bytes,
        mime_type: str = "application/octet-stream",
        provenance: dict[str, Any] | None = None,
    ) -> ArtifactMeta:
        content_hash = "sha256:" + hashlib.sha256(data).hexdigest()
        key = f"{tenant_id}/{content_hash.split(':', 1)[1]}"
        self._client().put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime_type)
        return ArtifactMeta(
            id=new_id(),
            tenant_id=tenant_id,
            run_id=run_id,
            name=name,
            mime_type=mime_type,
            content_hash=content_hash,
            size_bytes=len(data),
            uri=f"s3://{self.bucket}/{key}",
            provenance=provenance or {},
        )

    async def get_bytes(self, meta: ArtifactMeta) -> bytes:  # pragma: no cover
        key = f"{meta.tenant_id}/{meta.content_hash.split(':', 1)[1]}"
        obj = self._client().get_object(Bucket=self.bucket, Key=key)
        return obj["Body"].read()


def build_artifact_store(settings: Any = None) -> ArtifactStore:
    from agent_os.config import get_settings

    settings = settings or get_settings()
    if settings.artifact_backend == "s3" and settings.artifact_s3_bucket:
        return S3ArtifactStore(settings.artifact_s3_bucket, settings.artifact_s3_endpoint_url)
    return LocalArtifactStore(settings.artifact_local_dir)
