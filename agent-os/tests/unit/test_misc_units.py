"""Redaction, state migrations, verification scoring, and tool validation units."""

import pytest
from agent_os.observability.redaction import redact
from agent_os.state.migrations import migrate_state, needs_migration
from agent_os.state.schema import STATE_SCHEMA_VERSION


# -- redaction --------------------------------------------------------------
def test_redaction_masks_sensitive_keys():
    data = {"api_key": "sk-abc", "password": "hunter2", "nested": {"authorization": "Bearer x"}}
    out = redact(data)
    assert out["api_key"] == "***REDACTED***"
    assert out["password"] == "***REDACTED***"
    assert out["nested"]["authorization"] == "***REDACTED***"


def test_redaction_masks_secret_values_in_strings():
    out = redact({"note": "token is sk-ABCDEFGHIJKLMNOPQRST here"})
    assert "sk-ABCDEFGHIJKLMNOPQRST" not in out["note"]


def test_redaction_preserves_safe_data():
    out = redact({"count": 3, "name": "hello"})
    assert out == {"count": 3, "name": "hello"}


# -- state migrations -------------------------------------------------------
def test_migrate_v1_to_current():
    v1 = {
        "schema_version": 1,
        "run_id": "r",
        "tenant_id": "t",
        "graph": "g",
        "graph_version": "1.0.0",
        "record": {"notes": ["a note"]},
    }
    assert needs_migration(v1)
    migrated = migrate_state(v1)
    assert migrated["schema_version"] == STATE_SCHEMA_VERSION
    assert "uncertainties" in migrated["record"]
    assert migrated["record"]["assumptions"] == ["a note"]


def test_migrate_is_idempotent_when_current():
    current = {"schema_version": STATE_SCHEMA_VERSION, "record": {}}
    assert not needs_migration(current)
    assert migrate_state(current)["schema_version"] == STATE_SCHEMA_VERSION


# -- verification scoring ---------------------------------------------------
async def test_verifier_scoring():
    from agent_os.state.schema import RunState
    from agent_os.verification.checks import RequiredFieldsCheck
    from agent_os.verification.pipeline import Verifier

    state = RunState(run_id="r", tenant_id="t", graph="g", graph_version="1.0.0")
    state.output = {"a": 1, "b": 2}
    verifier = Verifier([RequiredFieldsCheck(["a", "b"])])
    summary = await verifier.verify(None, state)
    assert summary.passed and summary.score == 1.0

    state.output = {"a": 1}
    summary = await verifier.verify(None, state)
    assert not summary.passed
    assert summary.required_corrections


# -- tool input validation --------------------------------------------------
def test_tool_input_validation():
    from agent_os.tools.builtin import CalculatorTool

    tool = CalculatorTool()
    args = tool.validate_input({"expression": "2 + 3 * 4"})
    assert args.expression == "2 + 3 * 4"
    from pydantic import ValidationError as PydanticValidationError

    with pytest.raises(PydanticValidationError):
        tool.validate_input({"wrong": 1})


async def test_calculator_is_safe():
    from agent_os.tools.builtin import CalcIn, CalculatorTool

    tool = CalculatorTool()
    out = await tool.execute(CalcIn(expression="2 ** 5 + 1"), context={})
    assert out.result == 33.0
    with pytest.raises(ValueError):
        await tool.execute(CalcIn(expression="__import__('os')"), context={})
