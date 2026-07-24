"""Tool registry. Controlled initialization — no import-time global mutation."""

from __future__ import annotations

from agent_os.errors import NotFoundError
from agent_os.tools.base import Tool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        key = tool.meta.name
        if key in self._tools:
            raise ValueError(f"Tool '{key}' already registered")
        self._tools[key] = tool

    def get(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise NotFoundError(f"Tool '{name}' not registered", code="tool_not_found")
        return tool

    def has(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> list[str]:
        return sorted(self._tools)

    def all(self) -> list[Tool]:
        return list(self._tools.values())


def build_default_registry() -> ToolRegistry:
    """Register the built-in demonstration tools."""
    from agent_os.tools.builtin import (
        ArtifactWriterTool,
        CalculatorTool,
        KnowledgeLookupTool,
        SimulatedExternalOperationTool,
        TimestampTool,
    )

    registry = ToolRegistry()
    for tool in (
        TimestampTool(),
        CalculatorTool(),
        KnowledgeLookupTool(),
        ArtifactWriterTool(),
        SimulatedExternalOperationTool(),
    ):
        registry.register(tool)
    return registry
