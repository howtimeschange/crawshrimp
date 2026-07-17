from __future__ import annotations

from core.agent.models import OpsReview
from core.agent.onboarding import OnboardingCoordinator
from core.agent.soul_policy import evaluate_completion


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in values if item))


def _output_refs(value) -> list[str]:
    refs: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"output_ref", "run_ref", "artifact_ref"} and isinstance(item, str):
                refs.append(item)
            refs.extend(_output_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_output_refs(item))
    return _unique(refs)


def build_ops_review(store, turn_id: str, terminal_status: str) -> OpsReview:
    turn = store.get_turn(turn_id)
    events = store.list_events(turn_id)
    tool_calls = store.list_tool_calls_for_turn(turn_id)
    goal_event = store.get_latest_event(turn_id, "goal_identified")
    plan_event = store.get_latest_event(turn_id, "plan_created")
    goal = dict((goal_event or {}).get("payload") or {})
    plan = dict((plan_event or {}).get("payload") or {})
    onboarding_snapshot = None
    if str(goal.get("domain") or "") == "onboarding":
        onboarding_snapshot = OnboardingCoordinator(store).snapshot(turn_id)
    policy = evaluate_completion(goal, events, tool_calls, onboarding_snapshot)
    explore = store.get_explore_review_for_turn(turn_id)
    outcome = "failed" if str(terminal_status or "") == "expired" else str(terminal_status or "failed")
    if outcome == "completed" and explore and explore.get("state") == "one_off_completed":
        outcome = "one_off_completed"
    if outcome == "completed" and explore and explore.get("state") == "installed":
        outcome = "solidified"
    evidence_refs = _unique([
        event["event_id"]
        for event in events
        if event["type"] in {
            "toolchain_trace", "explore_findings", "explore_choice_required",
            "explore_one_off_completed", "result_files", "workspace_diff", "shell_task",
        }
    ])
    output_refs = _unique([
        ref
        for call in tool_calls
        for ref in _output_refs(call.get("output") or {})
    ])
    skills = [
        dict(event["payload"])
        for event in events
        if event["type"] == "skill_selected"
    ]
    findings = [f"turn finished with status {terminal_status}"]
    checkpoint = turn.get("checkpoint") if isinstance(turn.get("checkpoint"), dict) else {}
    reason = str(
        checkpoint.get("cancel_reason")
        or checkpoint.get("interrupt_reason")
        or checkpoint.get("error")
        or checkpoint.get("recovery_reason")
        or ""
    )
    if reason:
        findings.append(reason)
    findings.extend(str(item) for item in policy["violations"])
    return OpsReview(
        review_id=f"review:{turn_id}",
        goal_id=str(goal.get("goal_id") or f"goal:{turn_id}"),
        plan_id=str(plan.get("plan_id") or f"plan:{turn_id}"),
        outcome=outcome,
        evidence_refs=evidence_refs,
        output_refs=output_refs,
        findings=_unique(findings),
        decisions=[f"terminal status accepted from Gateway: {terminal_status}"],
        persona_notes=list(policy["persona_notes"]),
        skill_trace=[
            {"skill_id": str(item.get("skill_id") or ""), "version": str(item.get("version") or "")}
            for item in skills
        ],
        memory_writes=[],
        next_actions=["Review blocked findings before the next execution"] if policy["violations"] else [],
        reusable_workflow_candidates=[],
    )
