"""Development-friendly identity and RBAC. Designed to later connect to OIDC.

The ``IdentityProvider`` abstraction returns a ``Principal`` (tenant + actor +
roles + permissions). The dev implementation trusts headers/config; a production
OIDC implementation would validate a bearer token and map claims to roles.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# Role → permission mapping. Extend per deployment.
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"runs:read", "approvals:read"},
    "operator": {
        "runs:read",
        "runs:create",
        "approvals:read",
        "approvals:resolve",
        "ops:execute",
    },
    "admin": {
        "runs:read",
        "runs:create",
        "runs:cancel",
        "approvals:read",
        "approvals:resolve",
        "ops:execute",
        "policy:manage",
    },
}


@dataclass
class Principal:
    tenant_id: str
    actor: str
    roles: list[str] = field(default_factory=list)

    @property
    def permissions(self) -> set[str]:
        perms: set[str] = set()
        for role in self.roles:
            perms |= ROLE_PERMISSIONS.get(role, set())
        return perms

    def has(self, permission: str) -> bool:
        return permission in self.permissions


class IdentityProvider(ABC):
    @abstractmethod
    async def authenticate(self, headers: dict[str, str]) -> Principal: ...


class DevIdentityProvider(IdentityProvider):
    """Trusts ``X-Tenant-Id`` / ``X-Actor`` / ``X-Roles`` headers, falling back to
    configured defaults. NOT for production — swap for an OIDC provider."""

    def __init__(
        self, default_tenant: str, default_actor: str, default_roles: list[str] | None = None
    ):
        self.default_tenant = default_tenant
        self.default_actor = default_actor
        self.default_roles = default_roles or ["operator"]

    async def authenticate(self, headers: dict[str, str]) -> Principal:
        lower = {k.lower(): v for k, v in headers.items()}
        roles_hdr = lower.get("x-roles")
        roles = [r.strip() for r in roles_hdr.split(",")] if roles_hdr else self.default_roles
        return Principal(
            tenant_id=lower.get("x-tenant-id", self.default_tenant),
            actor=lower.get("x-actor", self.default_actor),
            roles=roles,
        )
