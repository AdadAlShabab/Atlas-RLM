from types import SimpleNamespace

from atlas.router.gate import run_gate


def test_weak_model_is_blocked(env):
    def weak(task):
        return SimpleNamespace(answer={"content": "", "findings": {}}, status="partial")

    report = run_gate(env["store"], env["bundle"].truth, env["config"],
                      rlm_runner=weak, persist=False)
    assert report.passed is False
    assert report.rlm_score < report.baseline_score + report.margin


def test_scripted_policy_passes_gate(full_env):
    """Gate plumbing plus the real scripted policy on the full corpus."""
    report = run_gate(full_env["store"], full_env["bundle"].truth, full_env["config"],
                      margin=0.15, persist=False)
    assert report.passed is True, (report.reason, report.per_task)
    assert report.rlm_score == 1.0
    assert {t["task_id"] for t in report.per_task} == {"D2", "D4", "D5", "D6"}
    assert all(t["status"] == "complete" for t in report.per_task), report.per_task
