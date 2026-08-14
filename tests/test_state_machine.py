import pytest

from coordinator.state import (
    AssessmentState,
    AssessmentStateMachine,
    Budget,
    BudgetExceeded,
    InvalidTransition,
    strategy_signature,
)


def test_legal_transition_sequence():
    sm = AssessmentStateMachine()
    sequence = [
        AssessmentState.RECON,
        AssessmentState.HYPOTHESIS,
        AssessmentState.TEST,
        AssessmentState.OBSERVE,
        AssessmentState.EVIDENCE,
        AssessmentState.CANDIDATE,
        AssessmentState.VALIDATE,
        AssessmentState.REPORT,
        AssessmentState.DONE,
    ]
    for state in sequence:
        sm.transition(state)
    assert sm.is_terminal()


def test_illegal_transition_rejected():
    sm = AssessmentStateMachine()
    with pytest.raises(InvalidTransition):
        sm.transition(AssessmentState.VALIDATE)


def test_fail_path_retries_then_gives_up():
    sm = AssessmentStateMachine()
    sm.transition(AssessmentState.RECON)
    sm.transition(AssessmentState.HYPOTHESIS)
    sm.transition(AssessmentState.TEST)
    sm.transition(AssessmentState.OBSERVE)
    sm.transition(AssessmentState.EVIDENCE)
    sm.transition(AssessmentState.CANDIDATE)
    sm.transition(AssessmentState.VALIDATE)
    sm.transition(AssessmentState.RETRY)
    sm.transition(AssessmentState.HYPOTHESIS)  # loop back for another attempt


def test_max_tool_calls_budget_exceeded():
    budget = Budget(max_tool_calls=2)
    budget.record_tool_call()
    budget.record_tool_call()
    with pytest.raises(BudgetExceeded):
        budget.record_tool_call()


def test_repeated_strategy_limit():
    budget = Budget(repeated_strategy_limit=2)
    sig = strategy_signature("http_request", "http://x/y", "sql_boolean")
    budget.record_strategy(sig)
    budget.record_strategy(sig)
    with pytest.raises(BudgetExceeded):
        budget.record_strategy(sig)


def test_strategy_signature_distinguishes_payload_class():
    sig_a = strategy_signature("http_request", "http://x/y", "sql_boolean")
    sig_b = strategy_signature("http_request", "http://x/y", "sql_time")
    assert sig_a != sig_b


def test_no_progress_streak_triggers_budget_exceeded():
    budget = Budget(no_progress_steps=3)
    budget.record_progress(new_evidence_count=0)
    budget.record_progress(new_evidence_count=0)
    with pytest.raises(BudgetExceeded):
        budget.record_progress(new_evidence_count=0)


def test_progress_resets_no_progress_streak():
    budget = Budget(no_progress_steps=2)
    budget.record_progress(new_evidence_count=0)
    budget.record_progress(new_evidence_count=1)  # resets streak
    budget.record_progress(new_evidence_count=0)  # should not raise, streak restarted
    assert budget.no_progress_streak == 1


def test_max_retries_budget_exceeded():
    budget = Budget(max_retries=1)
    budget.record_retry()
    with pytest.raises(BudgetExceeded):
        budget.record_retry()
