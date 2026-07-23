"""Shared company memory.

A minimal, portable memory store backed by the relational database. Retrieval
is keyword/recency based so it works on SQLite out of the box. For production,
replace :func:`search` with a pgvector similarity query (see README).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import MemoryItem


def remember(
    session: Session,
    content: str,
    *,
    namespace: str = "global",
    key: str | None = None,
    meta: dict | None = None,
    run_id: str | None = None,
) -> MemoryItem:
    """Persist a piece of memory and return it."""
    item = MemoryItem(
        namespace=namespace,
        key=key,
        content=content,
        meta=meta,
        run_id=run_id,
    )
    session.add(item)
    session.flush()
    return item


def search(
    session: Session,
    query: str,
    *,
    namespace: str | None = None,
    limit: int = 5,
) -> list[MemoryItem]:
    """Return memory items relevant to ``query``.

    Scoring is a simple keyword-overlap heuristic, with recency as a tiebreaker.
    """
    stmt = select(MemoryItem)
    if namespace is not None:
        stmt = stmt.where(MemoryItem.namespace == namespace)
    items = list(session.execute(stmt).scalars())

    terms = {t for t in _tokenize(query) if len(t) > 2}
    if not terms:
        items.sort(key=lambda i: i.created_at, reverse=True)
        return items[:limit]

    def score(item: MemoryItem) -> tuple[int, float]:
        tokens = set(_tokenize(item.content))
        overlap = len(terms & tokens)
        return overlap, item.created_at.timestamp()

    scored = [(score(i), i) for i in items]
    scored = [s for s in scored if s[0][0] > 0]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


def recent(session: Session, *, namespace: str | None = None, limit: int = 10) -> list[MemoryItem]:
    stmt = select(MemoryItem)
    if namespace is not None:
        stmt = stmt.where(MemoryItem.namespace == namespace)
    stmt = stmt.order_by(MemoryItem.created_at.desc()).limit(limit)
    return list(session.execute(stmt).scalars())


def _tokenize(text: str) -> list[str]:
    return [t for t in "".join(c.lower() if c.isalnum() else " " for c in text).split() if t]
