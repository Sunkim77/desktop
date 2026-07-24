"""Distinct memory services (not one vector DB). All reads/writes are tenant-scoped.

  - working:     current graph state (owned by the kernel/checkpoints; accessor here)
  - conversation: prior messages within a thread
  - episodic:    summaries and outcomes of prior runs
  - semantic:    embedded retrieval (pgvector in prod, in-Python cosine locally)
  - procedural:  approved reusable procedures
  - artifact:    generated files (delegated to the artifact repository)

Retention/deletion is provided per kind.
"""

from __future__ import annotations

from typing import Any

from persistence.repositories.misc import MemoryRepository
from sqlalchemy.ext.asyncio import AsyncSession

from agent_os.memory.embeddings import cosine_similarity, embed


class _BaseMemory:
    kind = "base"

    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self.repo = MemoryRepository(session)
        self.tenant_id = tenant_id

    async def clear(self) -> int:
        return await self.repo.delete_for_tenant(self.tenant_id, self.kind)

    async def count(self) -> int:
        return await self.repo.count(self.tenant_id, self.kind)


class ConversationMemory(_BaseMemory):
    kind = "conversation"

    async def append(
        self, thread_id: str, role: str, content: str, run_id: str | None = None
    ) -> None:
        await self.repo.add(
            tenant_id=self.tenant_id,
            kind=self.kind,
            thread_id=thread_id,
            run_id=run_id,
            content={"role": role, "content": content},
        )

    async def history(self, thread_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self.repo.list(
            self.tenant_id, kind=self.kind, thread_id=thread_id, limit=limit
        )
        return [r.content for r in rows]


class EpisodicMemory(_BaseMemory):
    kind = "episodic"

    async def record_outcome(
        self, run_id: str, graph: str, summary: str, outcome: str, thread_id: str | None = None
    ) -> None:
        await self.repo.add(
            tenant_id=self.tenant_id,
            kind=self.kind,
            run_id=run_id,
            thread_id=thread_id,
            content={"graph": graph, "summary": summary, "outcome": outcome},
        )

    async def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self.repo.list(self.tenant_id, kind=self.kind, limit=limit)
        return [r.content for r in rows]


class SemanticMemory(_BaseMemory):
    kind = "semantic"

    async def add(self, text: str, metadata: dict[str, Any] | None = None) -> None:
        await self.repo.add(
            tenant_id=self.tenant_id,
            kind=self.kind,
            content={"text": text, "metadata": metadata or {}},
            embedding=embed(text),
        )

    async def search(self, query: str, k: int = 3) -> list[dict[str, Any]]:
        rows = await self.repo.list(self.tenant_id, kind=self.kind, limit=1000)
        qv = embed(query)
        scored = [(cosine_similarity(qv, r.embedding or []), r.content) for r in rows]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"score": s, **c} for s, c in scored[:k]]


class ProceduralMemory(_BaseMemory):
    kind = "procedural"

    async def approve_procedure(self, name: str, steps: list[str], notes: str = "") -> None:
        await self.repo.add(
            tenant_id=self.tenant_id,
            kind=self.kind,
            key=name,
            content={"name": name, "steps": steps, "notes": notes, "approved": True},
        )

    async def list_procedures(self) -> list[dict[str, Any]]:
        rows = await self.repo.list(self.tenant_id, kind=self.kind, limit=200)
        return [r.content for r in rows]


class MemoryFacade:
    """Bundles the memory services for a tenant. Working memory is the run state
    itself (checkpoints), surfaced here for symmetry."""

    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self.conversation = ConversationMemory(session, tenant_id)
        self.episodic = EpisodicMemory(session, tenant_id)
        self.semantic = SemanticMemory(session, tenant_id)
        self.procedural = ProceduralMemory(session, tenant_id)
