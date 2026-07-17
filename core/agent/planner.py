from __future__ import annotations

from core.agent.goals import classify_goal
from core.agent.models import OpsGoal, OpsPlan, OpsPlanStep


ONBOARDING_STEPS = [
    OpsPlanStep(
        step_id="observe",
        label="观察当前页面",
        canonical_tool="browser.observe",
        evidence_requirements=["page_observation"],
    ),
    OpsPlanStep(
        step_id="knowledge",
        label="搜索历史知识",
        canonical_tool="knowledge.search",
        evidence_requirements=["knowledge_search_result"],
    ),
    OpsPlanStep(
        step_id="capability",
        label="搜索现有能力",
        canonical_tool="scripts.search",
        evidence_requirements=["capability_search_result"],
    ),
    OpsPlanStep(step_id="review", label="形成探查复核", evidence_requirements=["explore_review"]),
    OpsPlanStep(
        step_id="choice",
        label="等待一次性处理或固化选择",
        status="awaiting_approval",
        evidence_requirements=["one_off_or_solidify_choice"],
    ),
    OpsPlanStep(
        step_id="author",
        label="在批准后固化能力",
        canonical_tool="author.draft_adapter",
        evidence_requirements=["validated_artifact", "install_approval"],
    ),
]


def build_goal(turn: dict) -> OpsGoal:
    classified = classify_goal(str(turn.get("content") or ""))
    return OpsGoal(
        goal_id=f"goal:{turn['turn_id']}",
        session_id=str(turn["session_id"]),
        turn_id=str(turn["turn_id"]),
        user_text=str(classified.get("user_text") or turn.get("content") or ""),
        domain=str(classified.get("domain") or "general"),
        target_platforms=list(classified.get("target_platforms") or []),
        target_objects=list(classified.get("target_objects") or []),
        desired_outcome=str(classified.get("desired_outcome") or "answer_or_plan"),
        success_criteria=list(classified.get("success_criteria") or []),
    )


def build_plan(goal: OpsGoal, skills: list[dict]) -> OpsPlan:
    if goal.domain == "onboarding":
        return OpsPlan(
            plan_id=f"plan:{goal.turn_id}",
            goal_id=goal.goal_id,
            status="running",
            steps=[step.model_copy(deep=True) for step in ONBOARDING_STEPS],
            required_inputs=["explicit_browser_binding"],
            approval_points=["explore_choice", "author.install_adapter"],
            expected_outputs=["explore_review", "one_off_result_or_validated_adapter"],
            fallback_paths=["reuse_existing_capability", "one_off", "blocked_with_evidence"],
        )
    return OpsPlan(
        plan_id=f"plan:{goal.turn_id}",
        goal_id=goal.goal_id,
        status="running",
        steps=[
            OpsPlanStep(
                step_id="respond",
                label="基于可核验证据回答或规划",
                evidence_requirements=["public_response"],
            )
        ],
        expected_outputs=["public_response"],
        fallback_paths=["ask_for_required_input", "blocked_with_reason"],
    )
