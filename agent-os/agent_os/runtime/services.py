"""RuntimeServices: controlled composition root for kernel dependencies.

Built once at startup (API/worker/CLI) and passed explicitly (no import-time
global mutation). Holds the singletons that are safe to share across runs.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_os.artifacts.store import ArtifactStore, build_artifact_store
from agent_os.config import Settings, get_settings
from agent_os.graphs.registry import GraphRegistry, build_registry
from agent_os.models.router import ModelRouter, build_default_router
from agent_os.policy.base import PolicyEngine
from agent_os.policy.engine import InProcessPolicyEngine, PolicyConfig
from agent_os.tools.registry import ToolRegistry, build_default_registry


@dataclass
class RuntimeServices:
    settings: Settings
    router: ModelRouter
    tools: ToolRegistry
    policy: PolicyEngine
    registry: GraphRegistry
    artifact_store: ArtifactStore

    @classmethod
    def build(cls, settings: Settings | None = None) -> RuntimeServices:
        settings = settings or get_settings()
        registry = build_registry(settings)
        # Merge each domain's declared policy config into a single engine.
        policy_config = PolicyConfig()
        for manifest in registry.list_manifests():
            if manifest.policy_config is not None:
                policy_config.tool_rules.update(manifest.policy_config.tool_rules)
                for sec in manifest.policy_config.default_allow_side_effects:
                    if sec not in policy_config.default_allow_side_effects:
                        policy_config.default_allow_side_effects.append(sec)
        return cls(
            settings=settings,
            router=build_default_router(settings),
            tools=build_default_registry(),
            policy=InProcessPolicyEngine(policy_config),
            registry=registry,
            artifact_store=build_artifact_store(settings),
        )
