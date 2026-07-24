"""Seed demo data: a default tenant and one completed research run."""

from __future__ import annotations

import asyncio

from agent_os.config import get_settings
from agent_os.observability.clock import new_id
from agent_os.runtime.kernel import CreateRunRequest, Kernel
from agent_os.runtime.services import RuntimeServices
from persistence.database import create_all, dispose_engine, session_scope
from persistence.models.core import Tenant


async def main() -> None:
    settings = get_settings()
    if settings.is_sqlite:
        await create_all()
    async with session_scope() as s:
        s.add(Tenant(id=new_id(), slug="default", name="Default Tenant"))
    kernel = Kernel(RuntimeServices.build(settings))
    run_id = await kernel.create_run(
        CreateRunRequest(
            graph="research",
            tenant_id="default",
            input={"question": "How does AgentOS enforce budgets?"},
        )
    )
    await kernel.execute_run(run_id)
    print(f"seeded tenant 'default' and research run {run_id}")
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
