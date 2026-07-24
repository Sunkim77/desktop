"""Durable human-approval requests. The kernel pauses a run while one is pending
and resumes from the checkpoint after resolution.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from persistence.models.core import Approval
from persistence.repositories.misc import ApprovalRepository
from sqlalchemy.ext.asyncio import AsyncSession

from agent_os.errors import ValidationError
from agent_os.observability.clock import utcnow
from agent_os.observability.events import EventEmitter, EventType
from agent_os.observability.redaction import redact


class ApprovalService:
    def __init__(self, session: AsyncSession, emitter: EventEmitter | None = None) -> None:
        self.repo = ApprovalRepository(session)
        self.emitter = emitter

    async def request(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_seq: int,
        action_description: str,
        tool_name: str | None,
        arguments: dict[str, Any],
        risk_level: str,
        policy_reason: str,
        ttl_seconds: int = 86_400,
    ) -> Approval:
        approval = await self.repo.create(
            run_id=run_id,
            tenant_id=tenant_id,
            checkpoint_seq=checkpoint_seq,
            action_description=action_description,
            tool_name=tool_name,
            arguments=redact(arguments),  # sanitize before persistence
            risk_level=risk_level,
            policy_reason=policy_reason,
            status="pending",
            expires_at=utcnow() + timedelta(seconds=ttl_seconds),
        )
        if self.emitter is not None:
            await self.emitter.emit_type(
                EventType.APPROVAL_REQUESTED,
                run_id=run_id,
                tenant_id=tenant_id,
                approval_id=approval.id,
                checkpoint_seq=checkpoint_seq,
                payload={"action": action_description, "risk": risk_level},
            )
        return approval

    async def _resolve(
        self, approval_id: str, status: str, approver: str, tenant_id: str | None
    ) -> Approval:
        approval = await self.repo.get(approval_id, tenant_id)
        if approval.status != "pending":
            raise ValidationError(
                f"Approval {approval_id} already {approval.status}",
                code="approval_not_pending",
            )
        if approval.expires_at and approval.expires_at < utcnow():
            approval.status = "expired"
            raise ValidationError(f"Approval {approval_id} expired", code="approval_expired")
        approval.status = status
        approval.approver = approver
        approval.resolved_at = utcnow()
        if self.emitter is not None:
            await self.emitter.emit_type(
                EventType.APPROVAL_RESOLVED,
                run_id=approval.run_id,
                tenant_id=approval.tenant_id,
                approval_id=approval.id,
                payload={"status": status, "approver": approver},
            )
        return approval

    async def approve(
        self, approval_id: str, approver: str, tenant_id: str | None = None
    ) -> Approval:
        return await self._resolve(approval_id, "approved", approver, tenant_id)

    async def reject(
        self, approval_id: str, approver: str, tenant_id: str | None = None
    ) -> Approval:
        return await self._resolve(approval_id, "rejected", approver, tenant_id)

    async def list_pending(self, tenant_id: str) -> list[Approval]:
        return await self.repo.list_pending(tenant_id)

    async def get(self, approval_id: str, tenant_id: str | None = None) -> Approval:
        return await self.repo.get(approval_id, tenant_id)
