"""Graph registry with entry-point + env discovery (no central switch statement).

Domains are discovered from:
  1. the ``agent_os.domains`` entry-point group (installed packages), and
  2. the ``AGENT_OS_DOMAINS`` env list of ``module:attr`` paths (dev/editable).

Registration is explicit and controlled: build a ``GraphRegistry`` and call
``discover()`` — no import-time global mutation.
"""

from __future__ import annotations

import importlib
from importlib.metadata import entry_points

from agent_os.config import Settings, get_settings
from agent_os.errors import GraphNotFoundError
from agent_os.graphs.compat import check_manifest_compat
from agent_os.graphs.contract import DomainManifest
from agent_os.observability.logging import get_logger

_log = get_logger("graph_registry")


class GraphRegistry:
    def __init__(self) -> None:
        # key: (name, version) and name -> latest
        self._by_key: dict[tuple[str, str], DomainManifest] = {}
        self._latest: dict[str, DomainManifest] = {}

    def register(self, manifest: DomainManifest) -> None:
        report = check_manifest_compat(
            manifest.runtime_min_version,
            manifest.state_schema_version,
            manifest.checkpoint_version,
        )
        if not report.compatible:
            raise ValueError(
                f"Domain '{manifest.name}' v{manifest.version} incompatible: "
                + "; ".join(report.reasons)
            )
        key = (manifest.name, manifest.version)
        self._by_key[key] = manifest
        # Track latest by semantic version.
        from agent_os.graphs.compat import semver_gte

        existing = self._latest.get(manifest.name)
        if existing is None or semver_gte(manifest.version, existing.version):
            self._latest[manifest.name] = manifest
        _log.info("graph_registered", graph=manifest.name, version=manifest.version)

    def get(self, name: str, version: str | None = None) -> DomainManifest:
        if version is None:
            m = self._latest.get(name)
            if m is None:
                raise GraphNotFoundError(f"Graph '{name}' is not registered")
            return m
        m = self._by_key.get((name, version))
        if m is None:
            raise GraphNotFoundError(f"Graph '{name}' v{version} is not registered")
        return m

    def has(self, name: str) -> bool:
        return name in self._latest

    def list_names(self) -> list[str]:
        return sorted(self._latest)

    def list_manifests(self) -> list[DomainManifest]:
        return list(self._latest.values())

    def discover(self, settings: Settings | None = None) -> int:
        settings = settings or get_settings()
        count = 0
        # 1) entry points
        try:
            eps = entry_points(group="agent_os.domains")
        except TypeError:  # pragma: no cover - older importlib API
            eps = entry_points().get("agent_os.domains", [])  # type: ignore[attr-defined]
        for ep in eps:
            try:
                manifest = ep.load()
                self.register(manifest)
                count += 1
            except Exception as exc:
                _log.warning("domain_load_failed", entry_point=ep.name, error=str(exc))
        # 2) env paths (module:attr)
        for path in settings.domain_paths:
            try:
                manifest = _load_path(path)
                if (manifest.name, manifest.version) not in self._by_key:
                    self.register(manifest)
                    count += 1
            except Exception as exc:
                _log.warning("domain_env_load_failed", path=path, error=str(exc))
        return count


def _load_path(path: str) -> DomainManifest:
    module_name, _, attr = path.partition(":")
    module = importlib.import_module(module_name)
    manifest = getattr(module, attr or "MANIFEST")
    if not isinstance(manifest, DomainManifest):
        raise TypeError(f"{path} is not a DomainManifest")
    return manifest


def build_registry(settings: Settings | None = None) -> GraphRegistry:
    registry = GraphRegistry()
    registry.discover(settings)
    return registry
