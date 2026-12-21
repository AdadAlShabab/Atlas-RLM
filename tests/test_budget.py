import pytest

from atlas.rlm.budgets import Budget, BudgetExceeded
from atlas.rlm.engine import RLMEngine


def test_zero_dollar_budget_stops_with_partial(env):
    engine = RLMEngine(env["store"], env["config"])
    budget = Budget(max_iterations=5, max_sub_calls=10, max_usd=0.0, wall_clock_s=30)
    task = {"question": "What termination notice does CON-0002 require?",
            "kind": "lookup", "scope": {"sources": ["contracts"]}}
    result = engine.run(task, "auditor", budget=budget)
    assert result.status == "partial"
    assert result.budget["stopped_reason"] == "max_usd"
    assert "max_usd" in result.answer["notes"]
    assert result.budget["cost_usd"] == 0.0


def test_iteration_limit_is_a_hard_stop():
    budget = Budget(max_iterations=1)
    budget.begin_iteration()
    with pytest.raises(BudgetExceeded) as exc:
        budget.begin_iteration()
    assert exc.value.limit == "max_iterations"


def test_exhausted_iteration_budget_is_reported(env):
    engine = RLMEngine(env["store"], env["config"])
    budget = Budget(max_iterations=0, max_sub_calls=10, max_usd=1.0, wall_clock_s=30)
    task = {"question": "Count all error events in the log corpus.",
            "kind": "aggregation", "scope": {"sources": ["logs"]}}
    result = engine.run(task, "auditor", budget=budget)
    assert result.status == "partial"
    assert result.budget["iterations"] == 0
    assert result.budget["stopped_reason"] == "max_iterations"
    assert "stops=max_iterations" in result.answer["notes"]
