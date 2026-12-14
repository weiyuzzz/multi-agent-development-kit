"""Leader auto-review: recommendation logic and bounded PR summary."""

from madk_core.leader_auto_review import recommend, review_notice

SHA = "a" * 40


def test_recommend_merge_only_when_all_green():
    out = recommend(ci="success", head_matches=True, out_of_scope=[], pr_state="open")
    assert out["recommendation"] == "merge"
    assert out["human_confirmation_required"] is True


def test_recommend_holds_on_ci_failure_and_scope():
    out = recommend(ci="failure", head_matches=True,
                    out_of_scope=["etc/passwd"], pr_state="open")
    assert out["recommendation"] == "hold"
    assert "ci_failure" in out["reasons"]
    assert "files_outside_scope" in out["reasons"]


def test_recommend_holds_on_head_mismatch_and_pending():
    out = recommend(ci="pending", head_matches=False, out_of_scope=[], pr_state="open")
    assert out["recommendation"] == "hold"
    assert "head_differs_from_checkpoint" in out["reasons"]
    assert "ci_pending" in out["reasons"]


class FakeClient:
    def get_json(self, path, params=None):
        if path.endswith("/files"):
            return [{"filename": "src/madk_core/x.py"},
                    {"filename": "docs/y.md"}]
        if "/check-runs" in path:
            return {"total_count": 1, "check_runs": [
                {"head_sha": SHA, "status": "completed", "conclusion": "success"}]}
        if path.endswith("/status"):
            return {"sha": SHA, "total_count": 0, "state": "pending"}
        return {"state": "open", "head": {"sha": SHA}}


def test_review_notice_summary():
    notice = {
        "assignment_id": "asg_1", "issue_ref": "o/r#1", "worker": "w1",
        "event_type": "assignment.delivered", "checkpoint_commit": SHA,
        "pr_url": "https://github.com/o/r/pull/2",
    }
    out = review_notice(FakeClient(), notice, ["src/madk_core/", "docs/"])
    assert out["pr"] == "o/r#2"
    assert out["ci"] == "success"
    assert out["changed_files"] == 2
    assert out["recommendation"] == "merge"


def test_review_notice_out_of_scope_holds():
    notice = {
        "assignment_id": "asg_1", "issue_ref": "o/r#1", "worker": "w1",
        "event_type": "assignment.delivered", "checkpoint_commit": SHA,
        "pr_url": "https://github.com/o/r/pull/2",
    }
    out = review_notice(FakeClient(), notice, ["src/madk_core/"])
    assert out["out_of_scope_files"] == ["docs/y.md"]
    assert out["recommendation"] == "hold"


def test_review_notice_without_pr_holds():
    notice = {"assignment_id": "asg_1", "issue_ref": "o/r#1",
              "event_type": "assignment.handed_off", "checkpoint_commit": SHA}
    out = review_notice(FakeClient(), notice, [])
    assert out["recommendation"] == "hold"
    assert "no_pr_url" in out["reasons"]
