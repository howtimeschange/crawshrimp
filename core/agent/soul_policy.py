from __future__ import annotations


ONBOARDING_REQUIRED_TOOLS = {"browser.observe", "knowledge.search", "scripts.search"}


def evaluate_completion(goal: dict, events: list[dict], tool_calls: list[dict], onboarding_snapshot: dict | None = None) -> dict:
    event_types = {str(event.get("type") or "") for event in events}
    completed_tools = {
        str(call.get("tool_name") or "")
        for call in tool_calls
        if str(call.get("status") or "") == "completed"
    }
    violations: list[str] = []
    if str(goal.get("domain") or "") == "onboarding":
        if isinstance(onboarding_snapshot, dict):
            missing_steps = list(onboarding_snapshot.get("missing_steps") or [])
            if missing_steps:
                violations.append(f"missing onboarding steps: {', '.join(missing_steps)}")
            review_state = str(onboarding_snapshot.get("review_state") or "")
            recommendation = str(onboarding_snapshot.get("recommendation") or "")
            review = ((onboarding_snapshot.get("evidence") or {}).get("review"))
            if review is None:
                violations.append("missing persisted explore review evidence")
            elif recommendation != "reuse" and review_state not in {"one_off_completed", "installed"}:
                violations.append("missing authoritative onboarding choice outcome")
        else:
            missing_tools = sorted(ONBOARDING_REQUIRED_TOOLS - completed_tools)
            if missing_tools:
                violations.append(f"missing completed tools: {', '.join(missing_tools)}")
            if not ({"explore_findings", "explore_choice_required", "explore_one_off_completed"} & event_types):
                violations.append("missing persisted explore review evidence")
    return {
        "can_claim_success": not violations,
        "principles_checked": ["evidence_first", "no_fake_success", "approval_respect"],
        "violations": violations,
        "persona_notes": [
            "Evidence-first completion was checked against Gateway events and tool calls.",
            "Tool completion was not inferred from assistant text.",
        ],
    }
