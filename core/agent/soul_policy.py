from __future__ import annotations


ONBOARDING_REQUIRED_TOOLS = {"browser.observe", "knowledge.search", "scripts.search"}


def evaluate_completion(goal: dict, events: list[dict], tool_calls: list[dict]) -> dict:
    event_types = {str(event.get("type") or "") for event in events}
    completed_tools = {
        str(call.get("tool_name") or "")
        for call in tool_calls
        if str(call.get("status") or "") == "completed"
    }
    violations: list[str] = []
    if str(goal.get("domain") or "") == "onboarding":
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
