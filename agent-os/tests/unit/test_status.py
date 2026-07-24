import pytest
from agent_os.errors import IllegalStateTransition
from agent_os.runtime.status import RunStatus, assert_transition, can_transition, is_terminal


def test_valid_transitions():
    assert can_transition(RunStatus.CREATED, RunStatus.RUNNING)
    assert can_transition(RunStatus.RUNNING, RunStatus.WAITING_FOR_APPROVAL)
    assert can_transition(RunStatus.WAITING_FOR_APPROVAL, RunStatus.RUNNING)
    assert can_transition(RunStatus.RUNNING, RunStatus.COMPLETED)
    assert can_transition(RunStatus.RETRYING, RunStatus.RUNNING)


def test_illegal_transitions_rejected():
    assert not can_transition(RunStatus.COMPLETED, RunStatus.RUNNING)
    assert not can_transition(RunStatus.CREATED, RunStatus.COMPLETED)
    with pytest.raises(IllegalStateTransition):
        assert_transition(RunStatus.COMPLETED, RunStatus.RUNNING)


def test_terminal_states():
    assert is_terminal(RunStatus.COMPLETED)
    assert is_terminal(RunStatus.FAILED)
    assert is_terminal(RunStatus.CANCELLED)
    assert not is_terminal(RunStatus.RUNNING)


def test_terminal_states_have_no_outgoing():
    for terminal in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED):
        for dst in RunStatus:
            assert not can_transition(terminal, dst)
