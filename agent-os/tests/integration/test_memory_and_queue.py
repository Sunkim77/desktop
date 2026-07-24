"""Memory tenant isolation and durable queue leases."""

from agent_os.memory.services import MemoryFacade
from agent_os.runtime.queue import DBJobQueue


async def test_memory_tenant_isolation(session):
    mem_a = MemoryFacade(session, "tenant-a")
    mem_b = MemoryFacade(session, "tenant-b")
    await mem_a.semantic.add("durable checkpoints enable recovery", {"k": 1})
    await mem_b.semantic.add("unrelated content for tenant b", {"k": 2})

    hits_a = await mem_a.semantic.search("checkpoint recovery", k=5)
    hits_b = await mem_b.semantic.search("checkpoint recovery", k=5)
    # Each tenant only sees its own memory.
    assert len(hits_a) == 1
    assert len(hits_b) == 1
    assert hits_a[0]["text"].startswith("durable checkpoints")


async def test_conversation_memory_scoped(session):
    mem = MemoryFacade(session, "t1")
    await mem.conversation.append("thread-1", "user", "hello")
    await mem.conversation.append("thread-1", "assistant", "hi")
    await mem.conversation.append("thread-2", "user", "other")
    hist = await mem.conversation.history("thread-1")
    assert [m["content"] for m in hist] == ["hello", "hi"]


async def test_memory_deletion(session):
    mem = MemoryFacade(session, "t1")
    await mem.episodic.record_outcome("r1", "research", "did a thing", "completed")
    assert await mem.episodic.count() == 1
    await mem.episodic.clear()
    assert await mem.episodic.count() == 0


async def test_db_queue_lease_and_complete(db):
    q = DBJobQueue()
    await q.enqueue("run-123")
    lease = await q.lease("worker-1", lease_seconds=30)
    assert lease is not None and lease.run_id == "run-123"
    # A second lease attempt finds nothing (already leased, not expired).
    assert await q.lease("worker-2", lease_seconds=30) is None
    await q.complete(lease.job_id)


async def test_db_queue_recovers_expired_lease(db):
    q = DBJobQueue()
    await q.enqueue("run-abandoned")
    lease = await q.lease("worker-1", lease_seconds=0)  # expires immediately
    assert lease is not None
    recovered = await q.recover_abandoned()
    assert recovered == 1
    # Now re-leasable by another worker.
    lease2 = await q.lease("worker-2", lease_seconds=30)
    assert lease2 is not None and lease2.run_id == "run-abandoned"
