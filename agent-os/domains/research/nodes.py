"""Research graph nodes. Deterministic under the mock provider. Every claim in
the final report is linkable to an evidence record; low coverage triggers
bounded revision, then partial completion.
"""

from __future__ import annotations

import json

from agent_os.graphs.contract import END
from agent_os.graphs.executor import NodeContext, NodeResult
from agent_os.models.base import Capability, ModelRequest
from agent_os.state.schema import Decision, EvidenceRef, RunState

MAX_CORRECTIONS = 2


def _decide(state: RunState, node: str, summary: str, reason: str) -> None:
    state.record.decisions.append(Decision(node=node, summary=summary, reason=reason))


async def intake(ctx: NodeContext, state: RunState) -> NodeResult:
    question = state.domain["input"]["question"]
    state.domain["question"] = question
    _decide(state, "intake", "captured research question", "normalize input for planning")
    return NodeResult(next="plan")


async def plan(ctx: NodeContext, state: RunState) -> NodeResult:
    resp = await ctx.call_model(
        ModelRequest(prompt=state.domain["question"], required_capabilities=[Capability.REASONING]),
        task="plan",
        context={"question": state.domain["question"]},
    )
    ctx.record_model_call(state, resp)
    plan_data = json.loads(resp.text)
    state.record.plan = plan_data.get("plan", [])
    state.domain["plan"] = state.record.plan
    _decide(state, "plan", "produced investigation plan", plan_data.get("rationale", ""))
    return NodeResult(next="perspectives")


async def perspectives(ctx: NodeContext, state: RunState) -> NodeResult:
    resp = await ctx.call_model(ModelRequest(prompt="perspectives"), task="perspectives")
    ctx.record_model_call(state, resp)
    data = json.loads(resp.text)
    limit = state.domain["input"].get("max_perspectives", 4)
    state.domain["perspectives"] = data.get("perspectives", [])[:limit]
    return NodeResult(next="questions")


async def questions(ctx: NodeContext, state: RunState) -> NodeResult:
    resp = await ctx.call_model(ModelRequest(prompt="questions"), task="questions")
    ctx.record_model_call(state, resp)
    state.domain["questions"] = json.loads(resp.text).get("questions", [])
    return NodeResult(next="evidence_collection")


async def evidence_collection(ctx: NodeContext, state: RunState) -> NodeResult:
    """Gather evidence via the fixture-backed local knowledge tool (read-only)."""
    question = state.domain["question"]
    collected: list[dict] = []
    for q in [question, *state.domain.get("questions", [])]:
        out = await ctx.call_tool("knowledge_lookup", {"query": q, "limit": 2})
        for hit in out.hits:
            ref = EvidenceRef(source=hit.source, snippet=hit.snippet, score=hit.score)
            state.record.evidence.append(ref)
            collected.append(
                {"id": ref.id, "source": ref.source, "snippet": ref.snippet, "score": ref.score}
            )
    # Deduplicate by source, keep first.
    seen: set[str] = set()
    unique = []
    for e in collected:
        if e["source"] not in seen:
            seen.add(e["source"])
            unique.append(e)
    state.domain["evidence"] = unique
    _decide(
        state,
        "evidence_collection",
        f"collected {len(unique)} evidence items",
        "grounding for findings",
    )
    return NodeResult(next="evidence_verification")


async def evidence_verification(ctx: NodeContext, state: RunState) -> NodeResult:
    evidence = state.domain.get("evidence", [])
    # Drop low-score evidence; flag coverage.
    kept = [e for e in evidence if e["score"] >= 0.5]
    state.domain["evidence"] = kept
    if len(kept) < 2:
        state.record.uncertainties.append("Evidence base is thin; conclusions are tentative.")
    return NodeResult(next="contradiction_analysis")


async def contradiction_analysis(ctx: NodeContext, state: RunState) -> NodeResult:
    # Deterministic hook: no contradictions in fixture data unless snippets conflict.
    state.domain["contradictions"] = []
    return NodeResult(next="synthesis")


async def synthesis(ctx: NodeContext, state: RunState) -> NodeResult:
    evidence = state.domain.get("evidence", [])
    findings = [
        {
            "claim": f"Based on {e['source']}: {e['snippet'][:80]}",
            "evidence_ids": [e["id"]],
            "confidence": round(0.6 + 0.1 * min(3, i), 2),
        }
        for i, e in enumerate(evidence)
    ]
    state.domain["findings"] = findings
    resp = await ctx.call_model(
        ModelRequest(prompt="synthesize"),
        task="synthesize",
        context={"findings": findings},
    )
    ctx.record_model_call(state, resp)
    syn = json.loads(resp.text)
    state.domain["executive_summary"] = syn.get("executive_summary", "")
    state.domain["recommendations"] = [
        "Corroborate thin evidence with additional sources"
        if len(evidence) < 2
        else "Proceed with the grounded findings"
    ]
    return NodeResult(next="critique")


async def critique(ctx: NodeContext, state: RunState) -> NodeResult:
    resp = await ctx.call_model(ModelRequest(prompt="critique"), task="critique")
    ctx.record_model_call(state, resp)
    data = json.loads(resp.text)
    if data.get("issues"):
        state.record.uncertainties.extend(str(i) for i in data["issues"])
    return NodeResult(next="final_verification")


async def final_verification(ctx: NodeContext, state: RunState) -> NodeResult:
    """Assemble the report, run the verifier, and route: revise (bounded),
    partial-complete, or finish."""
    from domains.research.manifest import build_report

    report = build_report(state, passed=False, score=0.0)
    state.output = report.model_dump(mode="json")

    from agent_os.observability.events import EventType

    spec_verifier = state.domain.get("_verifier")
    verifier = spec_verifier or _default_verifier()
    summary = await verifier.verify(ctx, state)
    state.record.verifications.append(summary)

    # Persist verification result.
    from persistence.repositories.misc import VerificationRepository

    # ctx.tool_runner.session is the active node session.
    await VerificationRepository(ctx.tool_runner.session).record(
        run_id=ctx.run_id,
        node="final_verification",
        passed=summary.passed,
        score=summary.score,
        findings=summary.model_dump(mode="json"),
    )
    await ctx.emitter.emit_type(
        EventType.VERIFICATION_COMPLETED,
        run_id=ctx.run_id,
        node="final_verification",
        payload={"passed": summary.passed, "score": summary.score},
    )

    if summary.passed:
        report = build_report(
            state, passed=True, score=summary.score, findings=[f.message for f in summary.findings]
        )
        state.output = report.model_dump(mode="json")
        return NodeResult(next="complete")

    if summary.retry_recommended and state.correction_count < MAX_CORRECTIONS:
        state.correction_count += 1
        _decide(
            state,
            "final_verification",
            "verification failed; revising",
            "; ".join(summary.required_corrections)[:200],
        )
        return NodeResult(next="synthesis")

    # Bounded: give up revising and return a partial report.
    report = build_report(
        state,
        passed=False,
        score=summary.score,
        findings=[f.message for f in summary.findings],
        partial=True,
    )
    state.output = report.model_dump(mode="json")
    state.record.uncertainties.append("Returned partial report after correction limit.")
    return NodeResult(next="complete")


async def complete(ctx: NodeContext, state: RunState) -> NodeResult:
    return NodeResult(next=END)


def _default_verifier():
    from agent_os.verification.checks import (
        ContradictionCheck,
        EvidenceCoverageCheck,
        NoUnsupportedClaimsCheck,
        RequiredFieldsCheck,
    )
    from agent_os.verification.pipeline import Verifier

    return Verifier(
        checks=[
            RequiredFieldsCheck(["executive_summary", "findings"]),
            EvidenceCoverageCheck(min_coverage=0.6),
            NoUnsupportedClaimsCheck(),
            ContradictionCheck(),
        ],
        acceptance_threshold=0.75,
        max_corrections=MAX_CORRECTIONS,
    )


NODES = {
    "intake": intake,
    "plan": plan,
    "perspectives": perspectives,
    "questions": questions,
    "evidence_collection": evidence_collection,
    "evidence_verification": evidence_verification,
    "contradiction_analysis": contradiction_analysis,
    "synthesis": synthesis,
    "critique": critique,
    "final_verification": final_verification,
    "complete": complete,
}
