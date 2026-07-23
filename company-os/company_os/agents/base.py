"""Base agent abstraction shared by all roles."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..llm import ChatMessage, LLMClient


@dataclass
class AgentResult:
    role: str
    title: str
    output: str
    raw_messages: list[ChatMessage] = field(default_factory=list)


class Agent:
    """A named agent with a system prompt that calls the LLM adapter."""

    role: str = "agent"
    title: str = "Agent"
    system_prompt: str = "You are a helpful business agent."

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def build_messages(self, user_prompt: str, context: str | None = None) -> list[ChatMessage]:
        messages = [ChatMessage(role="system", content=self.system_prompt)]
        if context:
            messages.append(
                ChatMessage(
                    role="user",
                    content=f"Relevant company memory and context:\n{context}",
                )
            )
        messages.append(ChatMessage(role="user", content=user_prompt))
        return messages

    def run(self, user_prompt: str, context: str | None = None) -> AgentResult:
        messages = self.build_messages(user_prompt, context)
        output = self.llm.complete(messages)
        return AgentResult(
            role=self.role,
            title=self.title,
            output=output,
            raw_messages=messages,
        )
