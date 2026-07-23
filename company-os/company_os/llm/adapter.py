"""OpenAI-compatible model adapter with a deterministic mock mode.

The real adapter targets any OpenAI-compatible ``/chat/completions`` endpoint
(Kimi/Moonshot, OpenAI, local servers, etc.). The mock adapter produces stable,
offline responses so the whole system is runnable and testable without network
access or credentials.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache

import httpx

from ..config import Settings, get_settings


@dataclass
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


class LLMError(RuntimeError):
    """Raised when the model provider returns an error."""


class LLMClient:
    """Chat-completion client. Uses mock responses when ``mock_llm`` is set."""

    def __init__(self, settings: Settings):
        self.settings = settings

    # -- Public API ---------------------------------------------------------

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Return the assistant message content for ``messages``."""
        if self.settings.mock_llm:
            return _mock_completion(messages)
        return self._remote_completion(
            messages,
            temperature=temperature if temperature is not None else self.settings.llm_temperature,
            max_tokens=max_tokens if max_tokens is not None else self.settings.llm_max_tokens,
        )

    # -- Remote provider ----------------------------------------------------

    def _remote_completion(
        self, messages: list[ChatMessage], *, temperature: float, max_tokens: int
    ) -> str:
        if not self.settings.llm_api_key:
            raise LLMError(
                "LLM_API_KEY is not set. Set it, or run with MOCK_LLM=true for offline mode."
            )
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.settings.llm_model,
            "messages": [m.as_dict() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:  # pragma: no cover - network dependent
            raise LLMError(
                f"Model provider returned {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except httpx.HTTPError as exc:  # pragma: no cover - network dependent
            raise LLMError(f"Model provider request failed: {exc}") from exc

        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:  # pragma: no cover
            raise LLMError(f"Unexpected model response shape: {json.dumps(data)[:500]}") from exc


# -- Deterministic mock ----------------------------------------------------


def _digest(messages: list[ChatMessage]) -> str:
    joined = "\n".join(f"{m.role}:{m.content}" for m in messages)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:8]


def _mock_completion(messages: list[ChatMessage]) -> str:
    """Deterministic, structured mock output.

    The planner and reviewer prompts ask for JSON; we detect that intent and
    return valid JSON so downstream parsing works identically to a real model.
    """
    system = next((m.content for m in messages if m.role == "system"), "")
    user = next((m.content for m in reversed(messages) if m.role == "user"), "")
    tag = _digest(messages)

    lower_sys = system.lower()

    # Dispatch strictly on the agent's system prompt, which is unambiguous per
    # role. (Keying off the user prompt is unreliable: a reviewer's draft can
    # itself mention "plan" and "json".)
    if "you are the legal and compliance reviewer" in lower_sys:
        # Reviewer: emit a JSON verdict.
        verdict = {
            "recommendation": "approve",
            "risk_notes": [
                "No obvious regulatory blockers detected in mock review.",
                "Verify factual claims and pricing before external publication.",
            ],
            "requires_human_approval": False,
            "confidence": 0.72,
        }
        return json.dumps(verdict)

    if "you are the finalizer" in lower_sys:
        return (
            "Final deliverable (mock synthesis):\n"
            f"- Objective addressed with a concrete, actionable plan [{tag}].\n"
            "- Draft reviewed for legal/compliance risk.\n"
            "- Ready for execution pending any human approval."
        )

    if "you are the ceo" in lower_sys:
        # Planner: emit a JSON plan.
        objective = _extract_field(user, "Objective:") or user.strip()[:200]
        department = _extract_field(user, "Department:") or "operations"
        plan = {
            "summary": f"Plan to achieve: {objective}",
            "department": department,
            "steps": [
                f"Clarify the goal and constraints for '{objective}'.",
                f"Have the {department} specialist draft the deliverable.",
                "Run a legal/compliance review of the draft.",
                "Synthesize the final result for the requester.",
            ],
            "assigned_department": department,
        }
        return json.dumps(plan)

    # Generic specialist output.
    role_hint = _extract_field(system, "You are the") or "specialist"
    return (
        f"{role_hint.strip().rstrip('.')} deliverable [{tag}]:\n"
        f"1. Understood the request: {user.strip()[:160]}\n"
        "2. Proposed a structured approach with clear next actions.\n"
        "3. Highlighted assumptions and open questions for review."
    )


def _extract_field(text: str, label: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(label):
            return stripped[len(label):].strip()
    return None


@lru_cache
def get_llm_client() -> LLMClient:
    return LLMClient(get_settings())
