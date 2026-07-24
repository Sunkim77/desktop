"""Artifact service: wraps a byte store with DB metadata persistence and events.

This is what nodes/tools receive as ``artifact_store`` in their execution context,
so putting bytes and recording immutable metadata happen together in one txn.
"""

from __future__ import annotations

from typing import Any

from persistence.repositories.misc import ArtifactRepository
from sqlalchemy.ext.asyncio import AsyncSession

from agent_os.artifacts.store import ArtifactMeta, ArtifactStore
from agent_os.observability.events import EventEmitter, EventType


class ArtifactService:
    def __init__(
        self,
        store: ArtifactStore,
        session: AsyncSession,
        emitter: EventEmitter | None = None,
    ) -> None:
        self.store = store
        self.session = session
        self.emitter = emitter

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
        meta = await self.store.put(
            tenant_id=tenant_id,
            run_id=run_id,
            name=name,
            data=data,
            mime_type=mime_type,
            provenance=provenance,
        )
        repo = ArtifactRepository(self.session)
        await repo.create(
            id=meta.id,
            tenant_id=tenant_id,
            run_id=run_id,
            name=name,
            mime_type=mime_type,
            content_hash=meta.content_hash,
            size_bytes=meta.size_bytes,
            uri=meta.uri,
            version=meta.version,
            provenance=meta.provenance,
            meta={},
        )
        if self.emitter is not None:
            await self.emitter.emit_type(
                EventType.ARTIFACT_CREATED,
                run_id=run_id,
                tenant_id=tenant_id,
                artifact_id=meta.id,
                payload={"name": name, "mime_type": mime_type, "hash": meta.content_hash},
            )
        return meta

    async def get_bytes(self, meta: ArtifactMeta) -> bytes:
        return await self.store.get_bytes(meta)
