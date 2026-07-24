"""API dependency wiring. The app holds a single RuntimeServices/Kernel; requests
get an authenticated Principal and a per-request session.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from agent_os.runtime.kernel import Kernel
from agent_os.runtime.queue import JobQueue
from agent_os.runtime.services import RuntimeServices
from agent_os.security import DevIdentityProvider, Principal
from fastapi import Depends, Request
from persistence.database import session_scope
from sqlalchemy.ext.asyncio import AsyncSession


def get_services(request: Request) -> RuntimeServices:
    return request.app.state.services


def get_kernel(request: Request) -> Kernel:
    return request.app.state.kernel


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue


async def get_principal(request: Request) -> Principal:
    services: RuntimeServices = request.app.state.services
    provider = DevIdentityProvider(
        services.settings.dev_default_tenant, services.settings.dev_default_actor
    )
    return await provider.authenticate(dict(request.headers))


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


KernelDep = Depends(get_kernel)
ServicesDep = Depends(get_services)
QueueDep = Depends(get_queue)
PrincipalDep = Depends(get_principal)
SessionDep = Depends(get_session)
