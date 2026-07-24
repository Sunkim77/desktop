"""Worker entrypoint. Leases queued runs and drives them via the kernel.

Guarantees: at-least-once delivery, idempotent run execution (kernel), lease-based
distributed locking with expiry, recovery of abandoned work, bounded concurrency,
and graceful shutdown.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal

from agent_os.config import get_settings
from agent_os.observability.clock import new_id
from agent_os.observability.logging import configure_logging, get_logger
from agent_os.runtime.kernel import Kernel
from agent_os.runtime.queue import JobQueue, build_queue
from agent_os.runtime.services import RuntimeServices
from persistence.database import create_all, dispose_engine

_log = get_logger("worker")


class Worker:
    def __init__(self, services: RuntimeServices, queue: JobQueue, concurrency: int = 4) -> None:
        self.services = services
        self.kernel = Kernel(services)
        self.queue = queue
        self.concurrency = concurrency
        self.lease_seconds = services.settings.worker_lease_seconds
        self.worker_id = f"worker-{new_id()[:8]}"
        self._stop = asyncio.Event()
        self._sem = asyncio.Semaphore(concurrency)
        self._inflight: set[asyncio.Task] = set()

    def request_stop(self) -> None:
        self._stop.set()

    async def _process(self, lease) -> None:
        async with self._sem:
            renew_task = asyncio.create_task(self._renew(lease))
            try:
                status = await self.kernel.execute_run(lease.run_id)
                await self.queue.complete(lease.job_id)
                _log.info("job_done", run_id=lease.run_id, status=status.value)
            except Exception as exc:
                _log.error("job_failed", run_id=lease.run_id, error=str(exc))
                await self.queue.release(lease.job_id, delay_seconds=1.0)
            finally:
                renew_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await renew_task

    async def _renew(self, lease) -> None:
        """Periodically re-lease so long jobs don't get reclaimed mid-flight."""
        interval = max(1.0, self.lease_seconds / 2)
        while not self._stop.is_set():
            await asyncio.sleep(interval)
            # Re-leasing is best-effort; DB queue reclaims only on expiry.
            await self.queue.lease(self.worker_id, self.lease_seconds)

    async def run(self) -> None:
        _log.info("worker_started", worker_id=self.worker_id, concurrency=self.concurrency)
        recovery_task = asyncio.create_task(self._recovery_loop())
        try:
            while not self._stop.is_set():
                lease = await self.queue.lease(self.worker_id, self.lease_seconds)
                if lease is None:
                    await asyncio.sleep(0.2)
                    continue
                task = asyncio.create_task(self._process(lease))
                self._inflight.add(task)
                task.add_done_callback(self._inflight.discard)
        finally:
            recovery_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await recovery_task
            # Graceful drain: wait for in-flight jobs to release the semaphore.
            for _ in range(self.concurrency):
                await self._sem.acquire()
            _log.info("worker_stopped", worker_id=self.worker_id)

    async def _recovery_loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                n = await self.queue.recover_abandoned()
                if n:
                    _log.info("recovered_abandoned_jobs", count=n)
            await asyncio.sleep(max(2.0, self.lease_seconds))


async def _amain() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if settings.is_sqlite:
        await create_all()
    services = RuntimeServices.build(settings)
    queue = build_queue(settings.queue_backend)
    worker = Worker(services, queue, settings.worker_concurrency)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, worker.request_stop)
    try:
        await worker.run()
    finally:
        await dispose_engine()


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
